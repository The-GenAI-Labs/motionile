import json
import os
import re
import time
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

import boto3

RULE_DESCRIPTION = re.compile(r"^codebuild-(\d{1,12})-(\S+)$")
RULE_PREFIX = "codebuild-"
SSH_PORT = 22


@dataclass(frozen=True)
class SweepTarget:
    group_id: str
    topic_arn: str
    max_age_seconds: int
    release_project_name: str


def is_codebuild_ssh_rule(rule: Mapping[str, Any]) -> bool:
    return (
        not rule.get("IsEgress")
        and rule.get("IpProtocol") == "tcp"
        and rule.get("FromPort") == SSH_PORT
        and rule.get("ToPort") == SSH_PORT
        and bool(rule.get("CidrIpv4"))
        and str(rule.get("Description") or "").startswith(RULE_PREFIX)
    )


def build_of(rule: Mapping[str, Any]) -> tuple[int, str] | None:
    parsed = RULE_DESCRIPTION.match(str(rule.get("Description") or ""))
    if parsed is None:
        return None
    return int(parsed.group(1)), parsed.group(2)


def stale_rules(
    rules: Iterable[Mapping[str, Any]], now: int, target: SweepTarget, running_builds: set[str]
) -> list[Mapping[str, Any]]:
    stale: list[Mapping[str, Any]] = []
    for rule in rules:
        if not is_codebuild_ssh_rule(rule):
            continue
        build = build_of(rule)
        if build is None:
            stale.append(rule)
            continue
        opened_at, build_id = build
        if opened_at > now or now - opened_at > target.max_age_seconds or build_id not in running_builds:
            stale.append(rule)
    return stale


def running_release_builds(codebuild: Any, rules: Iterable[Mapping[str, Any]], target: SweepTarget) -> set[str]:
    prefix = f"{target.release_project_name}:"
    build_ids = sorted(
        {build[1] for rule in rules if (build := build_of(rule)) is not None and build[1].startswith(prefix)}
    )
    running: set[str] = set()
    for start in range(0, len(build_ids), 100):
        response = codebuild.batch_get_builds(ids=build_ids[start : start + 100])
        running.update(build["id"] for build in response.get("builds", []) if build.get("buildStatus") == "IN_PROGRESS")
    return running


def revoke(ec2: Any, group_id: str, rule: Mapping[str, Any]) -> None:
    ec2.revoke_security_group_ingress(
        GroupId=group_id,
        IpPermissions=[
            {
                "IpProtocol": "tcp",
                "FromPort": SSH_PORT,
                "ToPort": SSH_PORT,
                "IpRanges": [{"CidrIp": rule["CidrIpv4"]}],
            }
        ],
    )


def sweep(clients: Mapping[str, Any], target: SweepTarget, now: int) -> list[str]:
    ec2 = clients["ec2"]
    rules: list[Mapping[str, Any]] = []
    paginator = ec2.get_paginator("describe_security_group_rules")
    for page in paginator.paginate(Filters=[{"Name": "group-id", "Values": [target.group_id]}]):
        rules.extend(rule for rule in page["SecurityGroupRules"] if is_codebuild_ssh_rule(rule))
    stale = stale_rules(rules, now, target, running_release_builds(clients["codebuild"], rules, target))
    for rule in stale:
        revoke(ec2, target.group_id, rule)
    revoked = [f"{rule['SecurityGroupRuleId']} {rule['CidrIpv4']} {rule.get('Description', '')}" for rule in stale]
    if revoked:
        clients["sns"].publish(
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
        release_project_name=os.environ["RELEASE_PROJECT_NAME"],
    )
    clients = {name: boto3.client(name) for name in ("ec2", "sns", "codebuild")}
    return {"revoked": sweep(clients, target, int(time.time()))}
