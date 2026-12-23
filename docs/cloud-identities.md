# Cloud identities

The application selects cloud access with `CLOUD_PROVIDER=simulation|azure|aws`.
Simulation is the default. Azure uses `DefaultAzureCredential` and should run
with a managed identity; AWS uses boto3's default credential chain and should
run with an IAM role. Configure `AZURE_SUBSCRIPTION_ID` or `AWS_REGION` as
appropriate. Do not configure access keys, client secrets, or other static
cloud credentials in the application.

## Azure

Assign roles at the narrowest applicable subscription or resource-group scope:

### Read access

- **Reader** for inventory and resource detail reads.
- **Monitoring Reader** for Azure Monitor metrics and Activity Logs.

### Approved automation

Use a separate custom role, assigned only where automation is approved:

```json
{
  "Name": "CloudOps Approved VM and Tag Operator",
  "IsCustom": true,
  "Description": "Start, deallocate, restart virtual machines, and write resource tags.",
  "Actions": [
    "Microsoft.Compute/virtualMachines/start/action",
    "Microsoft.Compute/virtualMachines/deallocate/action",
    "Microsoft.Compute/virtualMachines/restart/action",
    "Microsoft.Resources/tags/write"
  ],
  "NotActions": [],
  "DataActions": [],
  "NotDataActions": [],
  "AssignableScopes": ["/subscriptions/<subscription-id>"]
}
```

The role does not grant write access to VM configuration or other resource
properties. Use a separate identity/scope for read and approved automation where
possible.

## AWS

Attach the read policy to the workload IAM role for inventory, metrics, and
CloudTrail lookups:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": [
        "ec2:DescribeInstances",
        "ec2:DescribeVpcs",
        "ec2:DescribeVolumes",
        "ec2:DescribeRegions",
        "cloudwatch:GetMetricStatistics",
        "cloudwatch:GetMetricData",
        "cloudwatch:ListMetrics",
        "cloudtrail:LookupEvents"
      ],
      "Resource": "*"
    }
  ]
}
```

Attach the following separate policy only to an identity authorized to perform
approved automation. Scope instance actions to the instances that may be
operated; scope tag actions to the EC2 resource types the application manages.

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": [
        "ec2:StartInstances",
        "ec2:StopInstances",
        "ec2:RebootInstances"
      ],
      "Resource": "arn:aws:ec2:*:<account-id>:instance/*"
    },
    {
      "Effect": "Allow",
      "Action": [
        "ec2:CreateTags",
        "ec2:DeleteTags"
      ],
      "Resource": [
        "arn:aws:ec2:*:<account-id>:instance/*",
        "arn:aws:ec2:*:<account-id>:volume/*",
        "arn:aws:ec2:*:<account-id>:vpc/*"
      ]
    }
  ]
}
```

Replace placeholders and narrow region, account, resource, and tag conditions
for the deployment before assigning either policy.
