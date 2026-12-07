# Retained test ownership and CI

This inventory covers the test modules retained from the former control-plane
workspace at `44a57e85b7cb6616087b1ea6f8039a5013dc4090`. File names in each
table are relative to its heading. An owner CI entry identifies where current
coverage belongs. A run is listed separately when its result was inspected.

## Runs checked

| CI job | Tested revision | Observed result |
| --- | --- | --- |
| [Control Plane Tests owner-stack](https://github.com/FyberLabs/infra/actions/runs/47857743010/job/146765082823) | `0ec843eb0c07f0275dd5675ef4056330c44f38dc` | Eight cases passed without skips with zero overrides. This run predates the Listing and invoice isolation coverage below. |
| [DB installed qualification](https://github.com/FyberLabs/infra/actions/runs/47761811186/job/146439630920) | `5320d33657bdc39b1ff0eed4c912caff97ade0f3` | The history batch ran. Two legacy cases failed because `DATABASE_URL` was missing. [Infra tracker](https://github.com/FyberLabs/infra/issues/4497) |
| [Edge installed qualification](https://github.com/FyberLabs/infra/actions/runs/47761811186/job/146440951366) | `a17f357a186658146a8a6793db72d9330c99ec29` | The suite command exited 2 and JUnit was missing. The live gateway journey remains unverified by this run. [Infra test tracker](https://github.com/FyberLabs/infra/issues/4338) · [reporting tracker](https://github.com/FyberLabs/infra/issues/4339) |
| [Identity installed qualification](https://github.com/FyberLabs/infra/actions/runs/47761811186/job/146448126742) | `52698f817b517a4a35a8079a0a89cc83285a2674` | 234 matching cases passed in source, wheel and rebuilt sdist without skips. |
| [Models installed qualification](https://github.com/FyberLabs/infra/actions/runs/47761811186/job/146449014354) | `24dac77384ca383d9692008529a62a1376186f72` | 34 matching cases passed in source, wheel and rebuilt sdist without skips. |
| [Tenancy installed qualification](https://github.com/FyberLabs/infra/actions/runs/47761811186/job/146451663766) | `29fd9abd64dd91f3e7aee89455f43fe398d08a46` | 45 matching cases passed in source, wheel and rebuilt sdist without skips. |

The [Infra suite catalog] registers owner-stack and the installed qualification
jobs. The cross-service runtime uses frozen installed dependencies, including
the tagged DB migration command and Payment owner migrations. Owner test paths
below refer to their own fixtures and configuration. DB history qualification
runs separately from its wheel tests through the [DB package entry point].
Control Plane Tests package CI checks the zero-override contract without
collecting the cross-service suite.

## `core/e2e-tests/tests`

| Retained module | Destination and status |
| --- | --- |
| `test_edge_step6_smoke.py` | Edge has the [same smoke test][Edge smoke]; Infra's `controlplane-edge-installed` entry selects Edge's nightly tests. See the failed result above. |
| `test_event_bus_e2e.py` | Control Plane Tests `owner-stack` runs [User to ACL and Payment to User][invoice]. |
| `test_event_wire_sources.py` | Events owns [versioned wire projection][Events projection] in package CI. Producer projections also live in Payment, Plane and AIuditor. The old test imports the workspace generator. |
| `test_marketplace_ai_e2e.py` | Control Plane Tests `owner-stack` runs [Marketplace purchase to AI inference][inference]. |
| `test_shared_marketplace_tenant.py` | Control Plane Tests `owner-stack` covers both default and overridden tenant settings. |

## `core/tests/tests/integration`

| Retained module | Destination and status |
| --- | --- |
| `test_aiuditor_rls.py` | [DB history qualification][DB histories] carries the original RLS and schema cases. |
| `test_aiuditor_size_and_lab_migration.py` | [DB history qualification][DB histories] carries the size and lab migration cases. |
| `test_billing_owner.py` | [Payment retained provider tests][Payment history] and DB's `qualification/preserved_provider_tests` retain this module. Payment's current invoice, scope and owner-boundary checks are separate. Execution of the preserved provider module remains unverified. |
| `test_contract_models.py` | [Models package CI][Models tests] carries the shared model contracts. |
| `test_directory_owner.py` | [Tenancy package CI][Tenancy tests] carries the scoped directory and transaction cases. |
| `test_gateway_rename_migration.py` | [DB history qualification][DB histories] carries the Gateway rename and replay cases. |
| `test_idle_tunnel_lease_migration.py` | [DB history qualification][DB histories] carries the idle tunnel upgrade. |
| `test_infrastructure.py` | Control Plane Tests `owner-stack` runs [PostgreSQL, GUC, event and HTTP fixture checks][infrastructure]. |
| `test_operator_ban_owner.py` | [User contracts] retain the original owner tests. The User service package entry point collects `core/user-service/tests`. Execution of the separate contracts module remains unverified. |
| `test_owner_migration_chains.py` | [DB history qualification][DB histories] carries owner heads, baselines and the scoped upgrade cases. |
| `test_owner_startup_ahead_postgres.py` | DB's history tests cover startup decisions. The real database-ahead test that also invokes Tenancy startup still needs a current owner entry point. [Version-skew tracker][DB skew] |
| `test_owner_startup_event_source_index.py` | [DB history qualification][DB histories] carries fresh, interrupted and existing-database paths. |
| `test_platform_budget_store.py` | DB installed qualification collects the [platform budget owner tests][DB budget]. |
| `test_platform_payment_store.py` | [Payment retained provider tests][Payment history] and DB's `qualification/preserved_provider_tests` retain the legacy shared schema checks. Execution of this specific preserved module remains unverified. |
| `test_postgres_events.py` | Infra `events-postgres` runs the [Events integration suite][Events integration], which carries the transactional outbox, delivery and contention cases. [Infra tracker](https://github.com/FyberLabs/infra/issues/3877) |
| `test_pricing_schema_migration.py` | [DB history qualification][DB histories] carries the upgrade, downgrade and ACL deduplication cases. |
| `test_rls_tenant_isolation.py` | [DB history qualification][DB histories] carries the shared billing and host binding policies. [Control Plane Tests owner-stack][invoice] also checks the native Payment schema with the restricted login against the invoice produced by its own webhook. |
| `test_roles_unique_per_tenant_migration.py` | [DB history qualification][DB histories] carries the role indexes, scope and replay. |
| `test_source_event_subscriptions.py` | Infra `events-postgres` runs the [Events integration suite][Events integration], which retains the source-filtered registration and overlapping delivery cases. |
| `test_subject_membership_migration.py` | [DB history qualification][DB histories] carries the per-membership uniqueness test. |
| `test_user_created_payload.py` | [Events package CI][Events tests] carries payload and envelope round trips. |

## `core/tests/tests/unit`

| Retained module | Destination and status |
| --- | --- |
| `test_ai_metering_models.py` | [Models package CI][Models tests] carries the model and metering validation. |
| `test_allocation_event_payloads.py` | [Events package CI][Events projection] validates the allocation schemas. The archive also checks rejection of commerce fields, tenant matching and early requests; equivalent coverage of those combined assertions still needs confirmation in Events. |
| `test_api_scaffolding_library.py` | [Core package CI][Core tests] carries the scaffolding wheel and import cases. |
| `test_base_wallet_verifier.py` | [Identity package CI][Identity tests] carries the verifier tests. |
| `test_billing_owner_wheel.py` | Payment owns the installed package boundary. Compare the archived wheel-dependency and public API assertions with [Payment package scope] before retiring this module. |
| `test_controlplane_envelope_parse.py` | [Events routing contract] checks invalid wire data, tenant mismatches and handler isolation. Exact coverage of the remaining parser helper cases is unverified. |
| `test_deploy_ref_promotion.py` | The former workspace promotion job is gone. Review the final-step credential and fail-closed checks against [Infra publication tests] before retiring the archive. |
| `test_directory_owner_wheel.py` | [Tenancy installed qualification][Tenancy tests] owns the directory wheel. Exact coverage of the archived dependency surface assertion is unverified. |
| `test_event_contracts.py` | [Events package CI][Events tests] carries the registry and schema assertions. |
| `test_identity_tenancy_libraries.py` | [Core package CI][Core tests] carries the legacy alias and owner wheel import tests. |
| `test_image_manifest.py` | The old cross-product manifest runner is gone. [Infra publication tests] and owner package checks are the destination for provenance and runtime identity checks that still apply. |
| `test_import_boundaries.py` | Core and the split owners now check their own package boundaries. The workspace-wide exception registry needs owner-by-owner reconciliation before this archive can be retired. [Core package checks][Core tests] |
| `test_library_contracts.py` | Database, models and release tooling were split across owners. The old shared registry and signature assertions still need reconciliation against the current DB, Models and [Infra publication tests]. |
| `test_listing_schema_compat.py` | Moved to the installed [Control Plane Tests runtime][Listing] with both absent-SKU input and populated-SKU round trip. Models CI also has a gRPC SKU case. |
| `test_marketplace_models.py` | [Models package CI][Models tests] carries Listing, purchase and review tests. |
| `test_migration_chain_contract.py` | [DB history qualification][DB histories] covers owner graph shape and frozen baselines. Remaining archive assertions about the combined workspace manifest need comparison before retirement. |
| `test_model_ownership.py` | DB owns the migration schema and Models owns shared DTOs. Reconcile the original mixed-registry and DDL checks against these owner suites. |
| `test_normalize_sync_sqlalchemy_url.py` | Control Plane Tests [root package CI][DB URLs] executes the original assertions and tests preserving the rest of the URL. |
| `test_operator_ban_owner_wheel.py` | [User contracts] own this wheel. The archived dependency-surface assertion still needs execution confirmation. |
| `test_owner_startup_ahead.py` | [DB history qualification][DB histories] carries these startup cases, and the DB PR contract command also selects the module. |
| `test_phase15_event_payloads.py` | [Events package CI][Events projection] owns the wire shapes. Marketplace and AI paths also publish envelopes in owner-stack. The archived budget-depleted and individual payload round trips still need comparison against Events. |
| `test_phase_b_assembly.py` | Infra's [operator smoke tests] carry current lease and operator checks. Reconcile the old multi-run assembly and input refusal cases before retiring. |
| Phase B multi-run result gate | Infra owns the operator smoke and its result handling. Preserve the old gate cases until the active policy checks have been matched. [Operator smoke tests] |
| `test_phase_b_native_controls.py` | Infra owns live smoke controls. Preserve the native refusal assertions until the current policy checks have been matched. [Operator smoke tests] |
| `test_phase_b_sandbox_outcomes.py` | Payment owns sandbox and settlement behavior. Preserve the archive until its qualifying outcome checks have been mapped to the current owner cases. [Payment integration][Payment integration] |
| `test_platform_payment_store_wheel.py` | DB and Payment own persistence and packaging. The standalone historical Store wheel assertions have no verified current run. |
| `test_production_entrypoints.py` | Owner package and image CI now checks installed entry points. The old combined Dockerfile scan has no current all-owner equivalent. [Payment package scope] |
| `test_routing_register_lock.py` | [Events integration][Events integration] covers PostgreSQL registration contention and retries. The separate logging and exception classification assertions need comparison against the owner suite. |
| `test_sdk_generate_image_pull.py` | SDK owns generator image preparation after the split. Keep the archive until the current SDK CI retry and refusal paths have been matched. |
| `test_spanopticon_snapshot.py` | Spanopticon owns operator snapshot and public package boundaries. Exact coverage of the archived export and refusal paths remains unverified. |
| `test_table_boundaries.py` | DB and the service owners now guard access by schema and role. The old SQL scanner's cases and named workspace exceptions still need owner review. [DB history qualification][DB histories] |
| `test_test_plane_freshness.py` | Infra owns TEST channel selection and [production freshness tests]. Keep distinct old TEST freshness cases until the current observation path has been matched. |
| `test_vm_overlay_secrets.py` | Control Plane Tests [package CI][ticket keys] covers Ed25519 key custody. The remaining VM overlay assertions refer to a removed Compose file; reconcile live portions with current Infra service configuration before retiring. |
| `test_workspace_dependencies.py` | Owner package CI verifies declared dependencies and installed wheels. Keep the archive while checking which cross-owner packaging boundary cases still have a supported target. |

## Retired workspace cases

- `test_ghcr_test_plan.py` tested one workspace-wide image planning job for
  carried digests, retired service names and a single deployment ref. Service
  image publication and TEST selection now belong to each owner and Infra.
- `test_phase_c_library_sync.py` tested a removed private library sync workflow.
  The active fixture installs its declared version-tagged owner dependencies.
- `test_preview_library_split.py` tested the removed one-time split preview.
  The individual owner repositories are already established.
- `test_workspace_test_plan.py` and `test_workspace_test_selection.py` tested
  the removed workspace workflow and its family selectors. Owner suites use
  their registered entry points.

The retired files remain available in the [pre-reconciliation tree]. The
remaining archived modules stay in the repository while the owner follow-ups
are reconciled.

[Infra suite catalog]: https://github.com/FyberLabs/infra/blob/main/config/nightly/suites.json
[DB package entry point]: https://github.com/hyperme-sh/controlplane-db/blob/5320d33657bdc39b1ff0eed4c912caff97ade0f3/scripts/check-package.sh
[DB histories]: https://github.com/hyperme-sh/controlplane-db/tree/5320d33657bdc39b1ff0eed4c912caff97ade0f3/qualification/history_tests
[DB budget]: https://github.com/hyperme-sh/controlplane-db/blob/5320d33657bdc39b1ff0eed4c912caff97ade0f3/tests/test_platform_budget_store.py
[DB skew]: https://github.com/hyperme-sh/controlplane-db/issues/61
[Edge smoke]: https://github.com/hyperme-sh/controlplane-edge/blob/a17f357a186658146a8a6793db72d9330c99ec29/tests/test_edge_step6_smoke.py
[Events projection]: https://github.com/hyperme-sh/controlplane-events/blob/b7b0123bbc4a05afa930209c8106983013401d7e/tests/test_event_wire_sources.py
[Events routing contract]: https://github.com/hyperme-sh/controlplane-events/blob/b7b0123bbc4a05afa930209c8106983013401d7e/tests/test_routing_consumer_contract.py
[Events integration]: https://github.com/hyperme-sh/controlplane-events/tree/b7b0123bbc4a05afa930209c8106983013401d7e/integration/tests
[Events tests]: https://github.com/hyperme-sh/controlplane-events/tree/b7b0123bbc4a05afa930209c8106983013401d7e/tests
[Models tests]: https://github.com/hyperme-sh/controlplane-models/tree/24dac77384ca383d9692008529a62a1376186f72/tests
[Identity tests]: https://github.com/hyperme-sh/controlplane-identity/tree/52698f817b517a4a35a8079a0a89cc83285a2674/tests
[Tenancy tests]: https://github.com/hyperme-sh/controlplane-tenancy/tree/29fd9abd64dd91f3e7aee89455f43fe398d08a46/tests
[Core tests]: https://github.com/hyperme-sh/controlplane-core/tree/ec7becd0c861ccbd43676dc1f95565e8bb620adc/tests
[User contracts]: https://github.com/hyperme-sh/user-service/tree/67dca68bcfd2621b6859bb7b7cbdc58dca5e55ec/core/user-service/contracts/tests
[Payment history]: https://github.com/hyperme-sh/payment-service/tree/c1b96fc052d33700c187c17c4c1535347eb9c8dd/tests_history
[Payment integration]: https://github.com/hyperme-sh/payment-service/tree/c1b96fc052d33700c187c17c4c1535347eb9c8dd/integration/tests
[Payment package scope]: https://github.com/hyperme-sh/payment-service/blob/c1b96fc052d33700c187c17c4c1535347eb9c8dd/tests_tools/test_package_scope.py
[Infra publication tests]: https://github.com/FyberLabs/infra/blob/main/scripts/nightly/test_release_preparation.py
[operator smoke tests]: https://github.com/FyberLabs/infra/tree/main/terraform/panopticon-test/owner-compose/operator-smoke/tests
[production freshness tests]: https://github.com/FyberLabs/infra/blob/main/scripts/test_production_freshness.py
[invoice]: runtime/tests/test_event_bus_e2e.py
[inference]: runtime/tests/test_marketplace_ai_e2e.py
[infrastructure]: runtime/tests/test_infrastructure.py
[Listing]: runtime/tests/test_listing_schema_compat.py
[DB URLs]: ../tests/test_normalize_sync_sqlalchemy_url.py
[ticket keys]: ../tests_tools/test_ticket_key_overlay.py
[pre-reconciliation tree]: https://github.com/hyperme-sh/controlplane-tests/tree/44a57e85b7cb6616087b1ea6f8039a5013dc4090/integration/core
