from typing import Final

from pydantic import BaseModel, ConfigDict

BEARER: Final = "Bearer"


class OAuthModel(BaseModel):
    model_config = ConfigDict(frozen=True)


class AuthorizationServerMetadata(OAuthModel):
    issuer: str
    authorization_endpoint: str
    token_endpoint: str
    registration_endpoint: str
    revocation_endpoint: str
    scopes_supported: list[str]
    response_types_supported: list[str]
    response_modes_supported: list[str]
    grant_types_supported: list[str]
    code_challenge_methods_supported: list[str]
    token_endpoint_auth_methods_supported: list[str]
    revocation_endpoint_auth_methods_supported: list[str]
    token_endpoint_auth_signing_alg_values_supported: list[str]
    revocation_endpoint_auth_signing_alg_values_supported: list[str]
    client_id_metadata_document_supported: bool
    authorization_response_iss_parameter_supported: bool
    service_documentation: str


class TokenResponse(OAuthModel):
    access_token: str
    token_type: str = BEARER
    expires_in: int
    refresh_token: str
    scope: str


class OAuthErrorResponse(OAuthModel):
    error: str
    error_description: str | None = None


class ClientRegistrationResponse(OAuthModel):
    client_id: str
    client_secret: str | None = None
    client_id_issued_at: int
    client_secret_expires_at: int | None = None
    client_name: str
    redirect_uris: list[str]
    grant_types: list[str]
    response_types: list[str]
    token_endpoint_auth_method: str
    client_uri: str | None = None
    logo_uri: str | None = None
    software_id: str | None = None
    software_version: str | None = None
    application_type: str | None = None


class RevocationResponse(OAuthModel):
    pass
