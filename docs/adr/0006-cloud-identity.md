# 0006: Use cloud SDK credential chains

## Decision

Default to the tenant-scoped simulation adapter. The Azure adapter uses
`DefaultAzureCredential`; AWS uses the boto3 default credential chain. Select
the provider and subscription or region through settings.

## Consequences

Managed identities and IAM roles can provide credentials without storing cloud
keys in application settings. SDK credential chains may also find other local
credentials. Real cloud mutation methods are not implemented. See
[cloud identities](../cloud-identities.md) and [architecture](../architecture.md).
