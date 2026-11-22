import json
import os
import re
import time
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

import boto3

OPENED_AT = re.compile(r"^codebuild-(\d+)-")
RULE_PREFIX = "codebuild-"


@dataclass(frozen=True)
class SweepTarget:
    group_id: str
    topic_arn: str
    max_age_seconds: int


def stale_rules(rules: Iterable[Mapping[str, Any]], now: int, max_age_seconds: int) -> list[Mapping[str, Any]]:
    stale: list[Mapping[str, Any]] = []
    for rule in rules:
        description = str(rule.get("Description") or "")
        if rule.get("IsEgress") or not description.startswith(RULE_PREFIX) or not rule.get("CidrIpv4"):
            continue
        opened_at = OPENED_AT.match(description)
        if opened_at is None or now - int(opened_at.group(1)) > max_age_seconds:
            stale.append(rule)
    return stale


def revoke(ec2: Any, group_id: str, rule: Mapping[str, Any]) -> None:
    ec2.revoke_security_group_ingress(
        GroupId=group_id,
        IpPermissions=[
            {
                "IpProtocol": rule["IpProtocol"],
                "FromPort": rule["FromPort"],
                "ToPort": rule["ToPort"],
                "IpRanges": [{"CidrIp": rule["CidrIpv4"]}],
            }
        ],
    )


def sweep(ec2: Any, sns: Any, target: SweepTarget, now: int) -> list[str]:
    rules: list[Mapping[str, Any]] = []
    paginator = ec2.get_paginator("describe_security_group_rules")
    for page in paginator.paginate(Filters=[{"Name": "group-id", "Values": [target.group_id]}]):
        rules.extend(page["SecurityGroupRules"])
    stale = stale_rules(rules, now, target.max_age_seconds)
    for rule in stale:
        revoke(ec2, target.group_id, rule)
    revoked = [f"{rule['SecurityGroupRuleId']} {rule['CidrIpv4']} {rule.get('Description', '')}" for rule in stale]
    if revoked:
        sns.publish(
            TopicArn=target.topic_arn,
            Subject="Motionile: stale CodeBuild SSH rules revoked",
            Message=json.dumps(
                {
                    "securityGroupId": target.group_id,
                    "maxAgeSeconds": target.max_age_seconds,
                    "revoked": revoked,
                    "runbook": "docs/runbooks/codebuild-pipeline.md#10-operations",
                }
            ),
        )
    return revoked


def handler(_event: Mapping[str, Any], _context: object) -> dict[str, list[str]]:
    target = SweepTarget(
        group_id=os.environ["SECURITY_GROUP_ID"],
        topic_arn=os.environ["ALERT_TOPIC_ARN"],
        max_age_seconds=int(os.environ["MAX_AGE_SECONDS"]),
    )
    revoked = sweep(boto3.client("ec2"), boto3.client("sns"), target, int(time.time()))
    return {"revoked": revoked}
