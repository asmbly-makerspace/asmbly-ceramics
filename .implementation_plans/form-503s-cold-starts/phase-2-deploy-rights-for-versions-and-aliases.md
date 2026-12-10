# Phase 2: Deploy rights for Lambda versions and aliases

> **Status:** [ ] Pending

Refs #64. This phase only adds rights to the bootstrap's execution role. A merge
deploys nothing: the maintainer applies it by hand (Admin actions). That has to
happen **before phase 3 merges**.

## Required reading

- `CLAUDE.md`, especially "Weaken the deploy role … without the maintainer asking for
  it". This phase adds rights under the role's existing name and tag conditions, and
  removes none.
- [Decision 0010](../../docs/decisions/0010-the-form-starts-from-a-snapstart-snapshot.md),
  "What has and has not been seen to work".
- [Decision 0003](../../docs/decisions/0003-one-function-boundary-per-environment.md)
  and [0005](../../docs/decisions/0005-the-http-apis-are-the-bootstraps.md): how the
  execution role is fenced (names, `aws:ResourceTag/Project`, the deny statements).
- `infra/bootstrap.yaml`:
  - `ChangeOwnPolicy` (`asmbly-ceramics-cfn-exec-change`), its `ChangeOwn` statement;
  - `InvokePermissionsForApiGatewayOnly`;
  - the role's inline `denials`.
- `tests/repo/test_bootstrap.py`:
  - `test_every_create_statement_requires_the_project_request_tag` (its `creating`
    regex and its allowed set, which already lists `ChangeOwn`);
  - `test_every_change_statement_requires_the_project_resource_tag`;
  - `test_only_api_gateway_may_be_given_invoke_permission`.
- [The bootstrap runbook, "Later changes to the bootstrap stack"](../../docs/runbooks/aws-bootstrap.md#later-changes-to-the-bootstrap-stack).
- AWS's documentation:
  - CloudFormation's handler permissions for `AWS::Lambda::Version` and
    `AWS::Lambda::Alias`, read on 9 December 2026 with
    `aws cloudformation describe-type --type RESOURCE --type-name <type>` (read only);
  - "Scaling AWS Lambda permissions with Attribute-Based Access Control": the table of
    actions that take `aws:ResourceTag`, which includes `PublishVersion`,
    `ListVersionsByFunction`, `CreateAlias`, `UpdateAlias`, `DeleteAlias`, `GetAlias`,
    `ListAliases` and `GetProvisionedConcurrencyConfig`. For a version or alias, the
    tag is the function's.

## Goal

The execution role (`asmbly-ceramics-cfn-exec`) can publish, read, list and delete the
versions and aliases of this project's own tagged functions. That is what SAM's
`AutoPublishAlias` and `VersionDeletionPolicy: Delete` (phase 3) make CloudFormation
call. It gets no other new right. In particular it gets no
`Put*ProvisionedConcurrencyConfig`, `PutRuntimeManagementConfig` or
`PutFunctionScalingConfig`, which would turn on a standing cost or another feature.

## Files to create

None.

## Files to modify

| Path | Change |
| --- | --- |
| `infra/bootstrap.yaml` | Eight actions added to `ChangeOwnPolicy`'s `ChangeOwn` statement, with a comment |
| `tests/repo/test_bootstrap.py` | Pins for the new actions and the absent ones; the `creating` regex's comment names `CreateAlias` |
| `.implementation_plans/form-503s-cold-starts/README.md` | Phase 2's tracker row |

## Implementation details

### infra

In `ChangeOwnPolicy` → `ChangeOwn`, after `lambda:DeleteFunctionConcurrency`:

```yaml
              # Versions and aliases (decision 0010: the form's SnapStart versions behind
              # its `live` alias). A version or alias takes no tag of its own; Lambda
              # checks aws:ResourceTag against its function's. DeleteFunction above also
              # deletes a version (VersionDeletionPolicy: Delete). No
              # Put*ProvisionedConcurrencyConfig: a standing cost the app doesn't use.
              - lambda:PublishVersion
              - lambda:ListVersionsByFunction
              - lambda:CreateAlias
              - lambda:UpdateAlias
              - lambda:DeleteAlias
              - lambda:GetAlias
              - lambda:ListAliases
              - lambda:GetProvisionedConcurrencyConfig
```

- The statement's `Resource` list already holds
  `arn:${AWS::Partition}:lambda:${AWS::Region}:${AWS::AccountId}:function:${ProjectSlug}-*`.
  IAM's `*` matches the qualified ARNs, `…:function:asmbly-ceramics-prod-form:live` and
  `…:function:asmbly-ceramics-prod-form:7`.
- Its condition, `aws:ResourceTag/Project = asmbly-ceramics`, is unchanged.
- The deny statements are unchanged. `HandsOffOtherProjects` still refuses anything
  carrying another project's tag.

Rights the role already holds and phase 3 also uses:

- `lambda:GetFunctionConfiguration`, `GetRuntimeManagementConfig` and
  `GetFunctionScalingConfig`: the version's read handler;
- `lambda:DeleteFunction`: the version's delete handler;
- `lambda:UpdateFunctionConfiguration`: setting `SnapStart` on the function;
- `lambda:AddPermission` / `RemovePermission` for `apigateway.amazonaws.com`: the
  alias's invoke permission;
- `apigateway:PATCH`: the integration's new URI.

The GitHub deploy roles (`GitHubDeployRoleStage`, `GitHubDeployRoleProd`) don't change.
They only make and run change sets, and hand the work to the execution role.

Rights CloudFormation's handlers list but this phase leaves out on purpose:

- `lambda:PutProvisionedConcurrencyConfig` and `DeleteProvisionedConcurrencyConfig`:
  called only when a version or alias sets `ProvisionedConcurrencyConfig`;
- `lambda:PutRuntimeManagementConfig`: only for a `RuntimePolicy`;
- `lambda:PutFunctionScalingConfig`: only with a capacity provider;
- `codedeploy:*`: only with `DeploymentPreference`.

Phase 3 sets none of these. If stage's first deploy is refused one of them anyway, the
refusal names it, the stack rolls back by itself, and adding it is a new reviewed
change to this file.

Where the template's size stands: the bootstrap template is uploaded to S3 (1 MB
limit, `test_the_template_fits_cloudformations_s3_size_limit`), so eight lines don't
matter. IAM's managed-policy limit (6,144 characters without whitespace) is already
pinned by `test_every_policy_fits_iams_size_limits`, which must still pass with the
eight actions. If it doesn't, move the eight into a new statement in
`RolesAndNamesPolicy` or `ApisAndNamesPolicy`, with the same resource and the same
`aws:ResourceTag/Project` condition, and name that statement in the tests below.

## Tests

In `tests/repo/test_bootstrap.py`:

- `test_the_execution_role_may_publish_and_alias_its_own_functions_only`:
  - the eight actions are in `ChangeOwn`;
  - `ChangeOwn`'s condition still requires `aws:ResourceTag/Project`, and its function
    resource is still `function:asmbly-ceramics-*`;
  - no other Allow statement holds any of the eight.
- `test_the_execution_role_cannot_turn_on_provisioned_concurrency_or_other_scaling`: no
  Allow statement of the execution role or either deploy role holds
  `lambda:PutProvisionedConcurrencyConfig`, `lambda:PutFunctionScalingConfig`,
  `lambda:PutRuntimeManagementConfig` or any `codedeploy:` action.
- `test_every_create_statement_requires_the_project_request_tag`: unchanged in
  substance. `lambda:CreateAlias` matches its `creating` regex inside `ChangeOwn`,
  which the allowed set already lists. The comment beside `"ChangeOwn"` becomes:
  "PutMetricAlarm also updates an alarm; CreateAlias is checked against its function's
  tag (an alias takes none)".
- The existing pins still pass, unchanged:
  - `test_every_change_statement_requires_the_project_resource_tag`;
  - `test_no_untag_right_so_a_resource_cannot_drop_its_project_tag`;
  - `test_only_api_gateway_may_be_given_invoke_permission`;
  - `test_every_policy_fits_iams_size_limits`;
  - the denials' pins.

## Acceptance criteria

1. `ChangeOwn` holds the eight actions above. Its resources and its
   `aws:ResourceTag/Project` condition are unchanged (#64: "adds rights only, under the
   same name and tag conditions").
2. No statement of the execution role or the deploy roles allows provisioned
   concurrency, scaling or runtime-management writes, or CodeDeploy.
3. No deny statement, boundary, trust policy or deploy role changes.
4. The plan says the update is applied by hand after this phase is on `main` and
   before phase 3 merges (README, Admin actions; this document's Admin actions).

## Verification

Before the pull request:

```bash
uv run ruff check . && uv run ruff format --check .
uv run mypy
uv run pytest --cov
uvx cfn-lint==1.57.1 infra/*.yaml
```

`infra/app.yaml` doesn't change in this phase, so `sam validate` and `sam build` aren't
needed. Running them does no harm.

Checklists:

- [ ] Every new action names `function:asmbly-ceramics-*` under
      `aws:ResourceTag/Project`; no `Resource: "*"`.
- [ ] No right over another project's resources, and the denials unchanged.
- [ ] No account ID, secret or address in the template or tests;
      `tests/repo/test_personal_data.py` passes.

After the merge and the maintainer's update (Admin actions), read only:

```bash
aws cloudformation describe-stacks --stack-name asmbly-ceramics-bootstrap \
  --query 'Stacks[0].[StackStatus,EnableTerminationProtection,length(Outputs)]'
# expect: ["UPDATE_COMPLETE", true, 10]
POLICY=$(aws iam list-policies --scope Local --path-prefix /asmbly-ceramics-bootstrap/ \
  --query "Policies[?PolicyName=='asmbly-ceramics-cfn-exec-change'].Arn" --output text)
aws iam get-policy-version --policy-arn "$POLICY" \
  --version-id "$(aws iam get-policy --policy-arn "$POLICY" --query Policy.DefaultVersionId --output text)" \
  --query 'PolicyVersion.Document.Statement[?Sid==`ChangeOwn`].Action' --output json | grep -c 'Alias\|Version'
# expect: 7 (PublishVersion, ListVersionsByFunction and the five alias actions)
```

The commands print the policy's ARN only into a shell variable, never into a public
log. Then run step 8 of the bootstrap runbook again, as its "Later changes" section
says.

## Rollout

- **What is done:** the merge deploys nothing; `deploy.yml` doesn't touch the bootstrap
  stack. Afterwards the maintainer runs
  [the bootstrap runbook's "Later changes to the bootstrap stack"](../../docs/runbooks/aws-bootstrap.md#later-changes-to-the-bootstrap-stack)
  from an up-to-date `main`.
- **Check:** the change set lists exactly one `Modify` of `ChangeOwnPolicy`, with
  `Replacement: False`. After it runs, the Verification commands above.
- **Who confirms:** the maintainer, who reads the change set before executing it.
- **Undo:** a failed update rolls back by itself. An update that succeeded is undone by
  reverting this pull request, merging the revert and running the same section again.
  Until phase 3 merges, the new rights are unused, so the undo changes nothing in the
  running app. After phase 3, undo phase 3 first. Without these rights, the next deploy
  of a stack that holds the alias would fail to update it.

## Admin actions

**Apply this update to `asmbly-ceramics-bootstrap`, by hand: after this phase is on
`main`, and before phase 3 merges.**

- The maintainer does it, following the runbook section above.
- Why not a template step in the deploy: the execution role and the deploy roles can't
  grant themselves rights, and the bootstrap stack is only ever deployed by the
  maintainer (decisions 0002 and 0003).
- If it is skipped and phase 3 merges, stage's deploy is refused
  `lambda:PublishVersion` and rolls back by itself. Prod's job doesn't run, and
  nothing in production changes. Apply the update, then run **Deploy** on `main` by
  hand.

## Hand-off

Filled in when the phase is done. Phase 3 relies on:

- [ ] `ChangeOwn` in `asmbly-ceramics-cfn-exec-change` allowing `lambda:PublishVersion`,
      `ListVersionsByFunction`, `CreateAlias`, `UpdateAlias`, `DeleteAlias`, `GetAlias`,
      `ListAliases` and `GetProvisionedConcurrencyConfig` on `asmbly-ceramics-*`
      functions carrying `Project=asmbly-ceramics`.
- [ ] **The maintainer's confirmation that the update is applied in AWS**, with the
      date, written into this section or the pull request. Phase 3 must not merge
      without it.
