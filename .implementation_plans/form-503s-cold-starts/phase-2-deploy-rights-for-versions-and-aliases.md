# Phase 2: Deploy rights for Lambda versions and aliases

> **Status:** [~] In progress

Refs #64. This phase only adds rights to the bootstrap's execution role. A merge
deploys nothing: Claude applies the bootstrap update with `--profile asmbly` from the
pull request's reviewed head, once its checks are green and before it merges (Admin
actions). It has to be in AWS **before phase 3's SnapStart reaches a deploy**.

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
| `docs/runbooks/aws-bootstrap.md` | "Later changes to the bootstrap stack": may be applied from a reviewed pull request's head before its merge, and by Claude when the maintainer has asked in the conversation; the check and the undo stay |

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
  Allow statement of the execution role, either deploy role or either boundary holds
  `lambda:PutProvisionedConcurrencyConfig`, `DeleteProvisionedConcurrencyConfig`,
  `lambda:PutFunctionScalingConfig`, `lambda:PutRuntimeManagementConfig` or any
  `codedeploy:` action, matched with `fnmatch` so that a wildcard action
  (`lambda:Put*`) that would cover one fails too.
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
4. The plan says Claude applies the update from the pull request's reviewed head after
   its checks are green and before it merges, with the change set checked to be only
   the expected `Modify` (README, Admin actions; this document's Admin actions).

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

After Claude's update (Admin actions), read only. Every command names
`--profile asmbly --region us-east-2` itself: Claude's shell calls don't keep the
runbook's `export AWS_PROFILE`.

```bash
A=(--profile asmbly --region us-east-2)   # an array: zsh does not split an unquoted string
aws "${A[@]}" cloudformation describe-stacks --stack-name asmbly-ceramics-bootstrap \
  --query 'Stacks[0].[StackStatus,EnableTerminationProtection,length(Outputs)]'
# expect: ["UPDATE_COMPLETE", true, 10]
POLICY=$(aws "${A[@]}" iam list-policies --scope Local --path-prefix /asmbly-ceramics-bootstrap/ \
  --query "Policies[?PolicyName=='asmbly-ceramics-cfn-exec-change'].Arn" --output text)
aws "${A[@]}" iam get-policy-version --policy-arn "$POLICY" \
  --version-id "$(aws "${A[@]}" iam get-policy --policy-arn "$POLICY" --query Policy.DefaultVersionId --output text)" \
  --query 'PolicyVersion.Document.Statement[?Sid==`ChangeOwn`].Action[]' --output text \
  | tr '\t' '\n' | sort > "$TMPDIR/live-change-own.txt"
uv run python -c 'import sys; sys.path.insert(0, "tests/repo"); from test_bootstrap import EXEC, actions; print("\n".join(actions(EXEC["ChangeOwn"])))' \
  | sort > "$TMPDIR/template-change-own.txt"
diff "$TMPDIR/live-change-own.txt" "$TMPDIR/template-change-own.txt" && echo same
# expect: same (the live ChangeOwn holds exactly the template's actions, the eight included)
```

The commands print the policy's ARN only into a shell variable, never into a public
log. Nothing with an ARN or the account ID goes into the pull request: of the change
set, Claude reports only its `Action`, `LogicalResourceId` and `Replacement` table. Then run step 8 of the bootstrap runbook again, as its "Later changes" section
says.

## Rollout

- **One pull request carries phases 1 to 3** (the maintainer's choice). A merge
  deploys `infra/app.yaml` and nothing of the bootstrap. So the bootstrap update goes
  in before the merge; if stage still refuses phase 3 (a right this phase left out),
  phase 1's fix doesn't reach prod either until a follow-up pull request lands, and a
  revert removes all three phases.
- **What is done:** `deploy.yml` doesn't touch the bootstrap stack. Once the pull
  request's checks are green and its reviews are done (the run's independent review
  and the cold whole-branch review; the maintainer's own pull request has no second
  approver), and before it merges, Claude, in an ordinary session with the maintainer
  (never the unattended `/offshore` run, whose guardrails block it), on the maintainer's word in that
  conversation, runs
  [the bootstrap runbook's "Later changes to the bootstrap stack"](../../docs/runbooks/aws-bootstrap.md#later-changes-to-the-bootstrap-stack)
  with `--profile asmbly --region us-east-2` on every command, from a checkout of the
  pull request's reviewed head commit, and notes that commit's SHA:
  1. The branch is up to date with `main` first, and
     `git diff origin/main -- infra/bootstrap.yaml` shows only this phase's lines (the
     eight actions and their comment), so the update can't undo a bootstrap change
     that landed on `main` meanwhile.
  2. Make the change set, check it, execute it.
  3. Merge with `--match-head-commit` on the applied SHA, or on a later head whose
     `infra/bootstrap.yaml` is unchanged from it.
- **Check:** before executing, the change set lists exactly one `Modify` of
  `ChangeOwnPolicy`, with `Replacement: False`, and nothing else; otherwise Claude
  deletes the change set and stops. After it runs, the Verification commands above
  (the live `ChangeOwn` equals the template's).
- **Who confirms:** Claude, who reads the change set before executing it and reports
  in a pull request comment the change set's table (no ARNs), the applied SHA, the
  stack's status and the Verification's result.
- **Undo:** a failed update rolls back by itself. An update that succeeded is undone by
  running the same section from the undo commit noted in the runbook's **Do**
  (`origin/main` before the merge), or, after the merge, by reverting the pull request and
  running it from the new `main`. While nothing deployed uses an alias, the new rights
  are unused, so the undo changes nothing in the running app. Once phase 3's alias is
  deployed, undo phases 1 and 3 first (one revert). Without these rights, the next deploy of a stack that
  holds the alias would fail to update it.

## Admin actions

**Claude applies the bootstrap update to `asmbly-ceramics-bootstrap`: after the pull
request's checks are green, from its reviewed head commit, and before it merges.**

- Claude does it in an ordinary session with the maintainer (not the `/offshore` run),
  on his word there, with
  `--profile asmbly --region us-east-2` on every command, following the Rollout above
  (branch up to date with `main`, the bootstrap diff only this phase's, the SHA noted)
  and the runbook section: make the change set, check it is only the expected `Modify` of
  `ChangeOwnPolicy` (`Replacement: False`), execute it, then run the Verification
  commands.
- The maintainer asked for this on 10 December 2026, after the plan was written. It
  doesn't reverse decision 0005's "run by the maintainer" or need a new record: the
  stack is still applied only through the runbook's section, by hand, and CLAUDE.md
  already lets Claude run a runbook step when the maintainer asks for it in the
  conversation. The pull request's Risk section says so.
- Why not a template step in the deploy: the execution role and the deploy roles can't
  grant themselves rights, and the bootstrap stack is only ever deployed by the
  runbook's section, by hand from a checkout, never by a merge (decisions 0002 and
  0003).
- If it is skipped and phase 3 merges, stage's deploy is refused
  `lambda:PublishVersion` and rolls back by itself. Prod's job doesn't run, and
  nothing in production changes. Apply the update, then run **Deploy** on `main` by
  hand.

## Hand-off

Built on branch `feat/form-503s-cold-starts` (the template and its pins; the AWS
update waits for Claude's apply, Admin actions). Phase 3 relies on:

- [x] `ChangeOwn` in `asmbly-ceramics-cfn-exec-change` allowing `lambda:PublishVersion`,
      `ListVersionsByFunction`, `CreateAlias`, `UpdateAlias`, `DeleteAlias`, `GetAlias`,
      `ListAliases` and `GetProvisionedConcurrencyConfig` on `asmbly-ceramics-*`
      functions carrying `Project=asmbly-ceramics`.
      Pinned by `test_the_execution_role_may_publish_and_alias_its_own_functions_only`
      and `test_the_execution_role_cannot_turn_on_provisioned_concurrency_or_other_scaling`
      in `tests/repo/test_bootstrap.py`. Nothing else: a version or alias property
      that needs `Put*ProvisionedConcurrencyConfig`, `PutRuntimeManagementConfig`,
      `PutFunctionScalingConfig` or CodeDeploy (`DeploymentPreference`) is refused.
- [ ] **Claude's confirmation that the update is applied in AWS** (the stack
      `UPDATE_COMPLETE` and the live `ChangeOwn` equal to the template's), with the date
      and the applied SHA, in a pull request comment (a commit would move the head away
      from what was applied). The pull request carrying phase 3 must not merge without
      it.
