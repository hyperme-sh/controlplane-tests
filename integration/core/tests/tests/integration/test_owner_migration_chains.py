"""Owner baselines must equal the actual old-chain 0053 PostgreSQL schema."""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import uuid

import pytest
from sqlalchemy import create_engine, text
from alembic.util.exc import CommandError
from alembic import command
from alembic.config import Config
from testcontainers.postgres import PostgresContainer

from controlplane_db import migrations
from spanopticon_tests.fixtures.postgres import normalize_sync_sqlalchemy_url, run_alembic_upgrade, alembic_ini_path
from spanopticon_tests.schema import schema_snapshot

pytestmark = pytest.mark.integration
ROOT = Path(__file__).resolve().parents[4]
CHAINS = ROOT / 'core/lib/controlplane-db/src/controlplane_db/migration_chains'


def snapshot(url):
    engine = create_engine(url)
    try:
        with engine.connect() as connection:
            return schema_snapshot(connection)
    finally:
        engine.dispose()


def execute(url, sql):
    engine = create_engine(url)
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql(sql, execution_options={'no_parameters': True})
    finally:
        engine.dispose()


@pytest.fixture(scope='module')
def databases():
    with PostgresContainer('postgres:17.12-alpine@sha256:af0fdbc877fc571fd90e131fc083cd84b6ab35e2123a34192592c016cffb8428', username='migration', password='local-test-only', dbname='source') as pg:
        url = normalize_sync_sqlalchemy_url(pg.get_connection_url())
        execute(url, 'CREATE ROLE controlplane; CREATE ROLE controlplane_app NOBYPASSRLS')
        run_alembic_upgrade(url)
        # No source connections may remain when copying its schema and data.
        admin = create_engine(url, isolation_level='AUTOCOMMIT')
        with admin.connect() as connection:
            for name in ('fresh', 'stamped', 'wrong_head', 'isolated', 'rollback', 'no_roles', 'reload', 'unversioned', 'reload_old', 'reload_fresh', 'reload_failure', 'marketplace_owners', 'marketplace_legacy', 'marketplace_fresh', 'reload_empty'):
                template = 'source' if name in ('stamped', 'rollback', 'reload', 'reload_failure', 'marketplace_owners', 'marketplace_legacy') else 'template0'
                connection.exec_driver_sql(f'CREATE DATABASE "{name}" TEMPLATE "{template}"')
        admin.dispose()
        yield {name: url.rsplit('/', 1)[0] + '/' + name for name in
               ('source', 'fresh', 'stamped', 'wrong_head', 'isolated', 'rollback', 'no_roles', 'reload', 'unversioned', 'reload_old', 'reload_fresh', 'reload_failure', 'marketplace_owners', 'marketplace_legacy', 'marketplace_fresh', 'reload_empty')}


def test_fresh_baselines_match_every_0053_database_object(databases):
    migrations.upgrade(databases['fresh'], baseline_only=True)
    expected, actual = snapshot(databases['source']), snapshot(databases['fresh'])
    differences = {name: {field: [expected['tables'].get(name, {}).get(field), value]
                         for field, value in table.items()
                         if expected['tables'].get(name, {}).get(field) != value}
                   for name, table in actual['tables'].items() if expected['tables'].get(name) != table}
    assert actual == expected, json.dumps(differences, indent=2)
    assert len(actual['tables']) == 80
    assert 'hypermesh_onboarding_runs' in actual['tables']
    assert len(actual['functions']) == 7
    assert migrations.current_heads(databases['fresh']) == {name: entry['baseline'] for name, entry in json.loads((CHAINS/'manifest.json').read_text())['chains'].items()}
    # Fresh baselines contain schema, not the private old-chain seed data.
    engine = create_engine(databases['fresh'])
    with engine.connect() as connection:
        assert connection.execute(text('SELECT count(*) FROM tenants')).scalar_one() == 0
    engine.dispose()


def test_stamp_then_upgrade_preserves_schema_and_existing_data(databases):
    url = databases['stamped']
    identity = str(uuid.uuid4())
    execute(url, f"INSERT INTO tenants (id,name,is_active) VALUES ('{identity}', 'baseline-preservation-test',false)")
    before = snapshot(url)
    migrations.stamp_baselines(url)
    migrations.upgrade(url, baseline_only=True)
    migrations.stamp_baselines(url)  # Idempotent only while every owner is at baseline.
    assert snapshot(url) == before
    engine = create_engine(url)
    with engine.connect() as connection:
        assert connection.execute(text('SELECT name FROM tenants WHERE id=:id'), {'id': identity}).scalar_one() == 'baseline-preservation-test'
        assert connection.execute(text('SELECT version_num FROM alembic_version')).scalar_one() == '0053_onboarding_runs'
    engine.dispose()


def test_other_mixed_revisions_cannot_be_stamped_or_implicitly_upgraded(databases, monkeypatch):
    url = databases['wrong_head']
    monkeypatch.setenv('DATABASE_URL', url)
    command.upgrade(Config(str(alembic_ini_path())), '0052_host_registrations')
    before = snapshot(url)
    with pytest.raises(ValueError, match='0053_onboarding_runs'):
        migrations.stamp_baselines(url)
    with pytest.raises(ValueError, match='explicit 0053'):
        migrations.upgrade(url)
    assert snapshot(url) == before
    assert set(migrations.current_heads(url).values()) == {None}
    run_alembic_upgrade(url)
    migrations.stamp_baselines(url)
    registry = json.loads((CHAINS / 'manifest.json').read_text())
    assert migrations.current_heads(url) == {chain: entry['baseline'] for chain, entry in registry['chains'].items()}
    assert snapshot(url) == snapshot(databases['source'])


def test_product_migration_changes_only_its_owner_head(databases, tmp_path):
    root = tmp_path / 'chains'
    shutil.copytree(CHAINS, root)
    migrations.upgrade(databases['isolated'], registry_path=root)
    before = migrations.current_heads(databases['isolated'], root)
    (root / 'hypermesh/versions/0054_test.py').write_text('''from alembic import op
revision = "hypermesh_planted_0054"
down_revision = "CURRENT_HEAD"
branch_labels = None
depends_on = None
def upgrade():
    op.execute("ALTER TABLE hypermesh_devices ADD COLUMN planted_test integer")
def downgrade():
    op.execute("ALTER TABLE hypermesh_devices DROP COLUMN planted_test")
'''.replace('CURRENT_HEAD', before['hypermesh']))
    migrations.upgrade(databases['isolated'], chains=['hypermesh'], registry_path=root)
    after = migrations.current_heads(databases['isolated'], root)
    assert after['hypermesh'] == 'hypermesh_planted_0054'
    assert {k:v for k,v in after.items() if k != 'hypermesh'} == {k:v for k,v in before.items() if k != 'hypermesh'}
    assert snapshot(databases['source']) != snapshot(databases['isolated'])


def test_failure_rolls_back_every_stamp_table(databases, tmp_path):
    root = tmp_path / 'chains'
    shutil.copytree(CHAINS, root)
    # A nonexistent last revision causes failure after earlier commands issued.
    registry = json.loads((root/'manifest.json').read_text())
    registry['chains']['payment_service']['baseline'] = 'missing_baseline'
    (root/'manifest.json').write_text(json.dumps(registry))
    with pytest.raises(CommandError, match="missing_baseline"):
        migrations.stamp_baselines(databases['rollback'], root)
    assert set(migrations.current_heads(databases['rollback']).values()) == {None}


def test_schema_diff_detects_rls_index_constraint_and_grant_drift(databases):
    url = databases['isolated']
    before = snapshot(url)
    execute(url, "ALTER TABLE hypermesh_devices DISABLE ROW LEVEL SECURITY; "
                 "CREATE INDEX planted_tenant_idx ON hypermesh_devices(tenant_id); "
                 "ALTER TABLE hypermesh_devices ADD CONSTRAINT planted_check CHECK (id IS NOT NULL); "
                 "GRANT SELECT ON hypermesh_devices TO controlplane_app")
    after = snapshot(url)
    for key in ('rls', 'indexes', 'constraints', 'grants'):
        assert before['tables']['hypermesh_devices'][key] != after['tables']['hypermesh_devices'][key]


def test_baselines_match_when_optional_app_roles_do_not_exist(migration_database):
    # The shared migration server is checked to have no controlplane/controlplane_app roles.
    url = migration_database('head')
    fresh = migration_database()
    migrations.upgrade(fresh, baseline_only=True)
    assert snapshot(url) == snapshot(fresh)


def test_cross_chain_foreign_keys_only_target_platform(databases):
    registry = json.loads((CHAINS/'manifest.json').read_text())
    owners = {table: chain for chain, entry in registry['chains'].items() for table in entry['tables']}
    engine = create_engine(databases['source'])
    with engine.connect() as connection:
        pairs = connection.execute(text("""SELECT child.relname,parent.relname FROM pg_constraint k
            JOIN pg_class child ON child.oid=k.conrelid JOIN pg_class parent ON parent.oid=k.confrelid
            JOIN pg_namespace n ON n.oid=child.relnamespace
            WHERE k.contype='f' AND n.nspname='public'""")).all()
    engine.dispose()
    for child, parent in pairs:
        assert owners[child] == owners[parent] or owners[parent] == 'platform'


def test_empty_or_partial_databases_cannot_be_stamped(databases):
    with pytest.raises(ValueError, match='0053_onboarding_runs'):
        migrations.stamp_baselines(databases['no_roles'])
    execute(databases['no_roles'], "CREATE TABLE alembic_version(version_num varchar(32)); "
            "INSERT INTO alembic_version VALUES ('0053_onboarding_runs')")
    with pytest.raises(ValueError, match='missing baseline tables'):
        migrations.stamp_baselines(databases['no_roles'])
    assert set(migrations.current_heads(databases['no_roles']).values()) == {None}


def test_reload_adopts_existing_database_and_is_repeatable(databases, tmp_path):
    from controlplane_db.startup import _owners
    url = databases['reload']
    before = snapshot(url)
    migrations.prepare_event_source_index(url)
    _owners(url)
    _owners(url)
    assert migrations.current_heads(url) == migrations.chain_heads()
    after = snapshot(url)
    assert after['tables'].pop('host_payout_addresses')['rls'] == [True, True]
    assert_journal_schema_delta(after)
    assert_subject_scope_delta(before, after)
    assert_cache_migration_delta(before, after)
    root = tmp_path / 'chains'
    shutil.copytree(CHAINS, root)
    (root / 'payment_service/versions/0054_reload.py').write_text(f"""from alembic import op
revision = 'payment_reload_0054'
down_revision = '{migrations.chain_heads()["payment_service"]}'
branch_labels = None
depends_on = None
def upgrade():
    op.execute('CREATE TABLE payment_reload_marker(id integer)')
def downgrade():
    pass
""")
    _owners(url, root)
    _owners(url, root)
    assert migrations.current_heads(url, root)['payment_service'] == 'payment_reload_0054'


def test_reload_refuses_unversioned_existing_schema(databases):
    from controlplane_db.startup import _owners
    url = databases['unversioned']
    execute(url, 'CREATE TABLE tenants (id uuid PRIMARY KEY)')
    before = snapshot(url)
    with pytest.raises(ValueError, match='unversioned existing'):
        _owners(url)
    assert snapshot(url) == before


def test_reload_refuses_0052_without_changing_it(databases, monkeypatch):
    from controlplane_db.startup import _owners
    url = databases['reload_old']
    monkeypatch.setenv('DATABASE_URL', url)
    command.upgrade(Config(str(alembic_ini_path())), '0052_host_registrations')
    before = snapshot(url)
    with pytest.raises(ValueError, match='0053_onboarding_runs'):
        _owners(url)
    assert snapshot(url) == before
    assert set(migrations.current_heads(url).values()) == {None}


def test_reload_fresh_database_uses_owner_schema(databases):
    from controlplane_db.startup import _owners
    _owners(databases['reload_fresh'], allow_empty=True)
    after = snapshot(databases['reload_fresh'])
    assert after['tables'].pop('host_payout_addresses')['rls'] == [True, True]
    assert_journal_schema_delta(after)
    before = snapshot(databases['source'])
    assert_subject_scope_delta(before, after)
    assert_cache_migration_delta(before, after)
    assert migrations.current_heads(databases['reload_fresh']) == migrations.chain_heads()


def test_reload_refuses_empty_database_without_bootstrap(databases, monkeypatch):
    from controlplane_db.startup import _owners
    monkeypatch.delenv('CONTROLPLANE_DB_BOOTSTRAP', raising=False)
    url = databases['reload_empty']
    before = snapshot(url)
    with pytest.raises(ValueError, match='refusing to create one'):
        _owners(url)
    assert snapshot(url) == before
    assert set(migrations.current_heads(url).values()) == {None}


def test_reload_upgrade_failure_rolls_back_adoption(databases, tmp_path):
    from controlplane_db.startup import _owners
    root = tmp_path / 'chains'
    shutil.copytree(CHAINS, root)
    (root / 'payment_service/versions/0054_failure.py').write_text(f"""from alembic import op
revision = 'payment_failure_0054'
down_revision = '{migrations.chain_heads()["payment_service"]}'
branch_labels = None
depends_on = None
def upgrade():
    op.execute('CREATE TABLE reload_failure_marker(id integer)')
    raise RuntimeError('planted reload failure')
def downgrade():
    pass
""")
    url = databases['reload_failure']
    migrations.prepare_event_source_index(url)
    before = snapshot(url)
    with pytest.raises(RuntimeError, match='planted reload failure'):
        _owners(url, root)
    assert snapshot(url) == before
    assert set(migrations.current_heads(url).values()) == {None}


@pytest.mark.parametrize("mode, database", [("owners", "marketplace_owners"), ("legacy", "marketplace_legacy"), ("owners", "marketplace_fresh")])
def test_startup_provisions_configured_marketplace_after_migrations(databases, monkeypatch, mode, database):
    from controlplane_tenancy import marketplace, startup
    url = databases[database]
    tenant = uuid.uuid4()
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("CONTROLPLANE_MIGRATION_MODE", mode)
    monkeypatch.setenv("CONTROLPLANE_DB_BOOTSTRAP", "1" if database == "marketplace_fresh" else "")
    monkeypatch.setattr(marketplace, "MARKETPLACE_TENANT_ID", tenant)
    if mode == "owners" and database == "marketplace_owners":
        migrations.prepare_event_source_index(url)
    assert startup.main() == 0
    assert startup.main() == 0
    engine = create_engine(url)
    try:
        with engine.begin() as connection:
            row = connection.execute(text("SELECT name, is_active FROM tenants WHERE id = :id"), {"id": tenant}).one()
            assert row.is_active is True
            assert row.name == f"Marketplace {tenant}"
            connection.execute(text("UPDATE tenants SET name = 'Existing marketplace' WHERE id = :id"), {"id": tenant})
            marketplace.ensure_marketplace_tenant(connection)
            assert connection.execute(text("SELECT name FROM tenants WHERE id = :id"), {"id": tenant}).scalar_one() == "Existing marketplace"
            connection.execute(text("UPDATE tenants SET is_active = false WHERE id = :id"), {"id": tenant})
        with pytest.raises(RuntimeError, match="inactive"), engine.begin() as connection:
            marketplace.ensure_marketplace_tenant(connection)
        with engine.connect() as connection:
            assert connection.execute(text("SELECT is_active FROM tenants WHERE id = :id"), {"id": tenant}).scalar_one() is False
    finally:
        engine.dispose()


def assert_cache_migration_delta(before, after):
    policy = after['tables'].pop('sociacl_witness_policy')
    assert [(c[0], c[1], c[2]) for c in policy['columns']] == [
        ('id', 'integer', True), ('revision', 'bigint', True),
        ('jwks', 'jsonb', True), ('history', 'jsonb', True),
    ]
    policy_constraints = {c[0]: c[2] for c in policy['constraints']}
    assert set(policy_constraints) == {'sociacl_witness_policy_pkey', 'ck_sociacl_policy_singleton', 'ck_sociacl_policy_revision'}
    assert policy_constraints['sociacl_witness_policy_pkey'] == 'PRIMARY KEY (id)'
    assert 'id = 1' in policy_constraints['ck_sociacl_policy_singleton']
    assert '9007199254740991' in policy_constraints['ck_sociacl_policy_revision']
    assert policy['rls'] == [False, False]
    assert not policy['policies'] and not policy['triggers'] and not policy['column_grants']
    assert all(grant[0] == 'OWNER' for grant in policy['grants'])
    state = after['tables'].pop('sociacl_keyring_state')
    assert [(c[0], c[1], c[2]) for c in state['columns']] == [
        ('principal', 'character varying(87)', True),
        ('head_floor', 'bigint', True),
        ('recovery_generation', 'bigint', True),
        ('wrap_generation', 'bigint', True),
        ('recovery', 'bytea', True),
        ('wraps', 'bytea', True),
    ]
    constraints = {c[0]: c[2] for c in state['constraints']}
    assert set(constraints) == {
        'sociacl_keyring_state_pkey', 'ck_sociacl_keyring_principal',
        'ck_sociacl_keyring_floor', 'ck_sociacl_recovery_generation',
        'ck_sociacl_wrap_generation',
    }
    assert constraints['sociacl_keyring_state_pkey'] == 'PRIMARY KEY (principal)'
    assert '{43}' in constraints['ck_sociacl_keyring_principal']
    for name in ['ck_sociacl_keyring_floor', 'ck_sociacl_recovery_generation', 'ck_sociacl_wrap_generation']:
        assert '9007199254740991' in constraints[name] and '>= 0' in constraints[name]
    assert state['rls'] == [False, False]  # Global principal state, no tenant access.
    assert not state['policies'] and not state['triggers'] and not state['column_grants']
    assert all(grant[0] == 'OWNER' for grant in state['grants'])
    import copy
    expected = copy.deepcopy(before)
    health = expected['tables']['hypermesh_device_health']
    health['columns'].extend([
        ['model_cache_hashes', 'jsonb', False, None, '', '', None],
        ['model_cache_available_bytes', 'bigint', False, None, '', '', None],
    ])
    health['constraints'].append(['ck_hypermesh_health_cache_available', 'c',
        'CHECK (model_cache_available_bytes IS NULL OR model_cache_available_bytes >= 0)', True])
    health['constraints'].sort(key=lambda row: row[0])
    jobs = expected['tables']['hypermesh_jobs']
    jobs['indexes'].append(['ix_hm_jobs_pending_device', "CREATE INDEX ix_hm_jobs_pending_device ON public.hypermesh_jobs USING btree (tenant_id, device_id, created_at, id) WHERE ((status)::text = 'pending'::text)"])
    jobs['indexes'].sort(key=lambda row: row[0])
    for column in jobs['columns']:
        if column[0] == 'source_ref':
            column[1] = 'character varying(1024)'
    jobs['columns'].extend([
        ['file_hash', 'character varying(256)', False, None, '', '', '"default"'],
        ['size_bytes', 'bigint', False, None, '', '', None],
    ])
    expected['tables']['hypermesh_host_registrations']['columns'].append(
        ['machine_identity', 'jsonb', False, None, '', '', None])
    expected['tables']['aiuditor_connections']['columns'].append(
        ['control_plane_id', 'character varying(128)', True, "'local'::character varying", '', '', '"default"'])
    identity = after['tables'].pop('aiuditor_machine_identities')
    assert identity['rls'] == [True, True]
    assert [(c[0], c[1], c[2]) for c in identity['columns']] == [
        ('authority_id', 'character varying(128)', True),
        ('tenant_id', 'uuid', True),
        ('control_plane_id', 'character varying(128)', True),
        ('device_id', 'uuid', True),
        ('request_id', 'uuid', True),
        ('state', 'jsonb', True),
        ('revoked', 'boolean', True),
    ]
    assert any(c[1] == 'p' and c[2] == 'PRIMARY KEY (authority_id, tenant_id, control_plane_id, device_id)' for c in identity['constraints'])
    assert len(identity['policies']) == 1
    assert 'app.current_tenant_id' in identity['policies'][0][4]
    assert 'app.current_tenant_id' in identity['policies'][0][5]
    crawl = after['tables'].pop('aiuditor_crawl_state')
    assert crawl['rls'] == [True, True]
    assert [(c[0], c[1], c[2]) for c in crawl['columns']] == [
        ('tenant_id', 'uuid', True), ('run_id', 'uuid', True),
        ('started_at', 'timestamp with time zone', True),
        ('finished_at', 'timestamp with time zone', False), ('error_count', 'integer', True),
    ]
    assert any(c[1] == 'p' and c[2] == 'PRIMARY KEY (tenant_id)' for c in crawl['constraints'])
    assert any(c[1] == 'f' and 'REFERENCES tenants(id)' in c[2] for c in crawl['constraints'])
    assert any(c[1] == 'c' and 'error_count >= 0' in c[2] for c in crawl['constraints'])
    assert len(crawl['policies']) == 1
    assert 'app.current_tenant_id' in crawl['policies'][0][4]
    assert 'app.current_tenant_id' in crawl['policies'][0][5]
    scoped = after['tables'].pop('aiuditor_private_model_admissions')
    assert scoped['rls'] == [True, True]
    assert {c[0] for c in scoped['columns']} == {
        'id', 'tenant_id', 'owner_sub', 'target', 'target_sha256', 'lab_job_id',
        'lab_device_id', 'status', 'evidence', 'audit', 'created_at',
    }
    assert len(scoped['policies']) == 1
    assert 'app.current_tenant_id' in scoped['policies'][0][4]
    assert 'app.current_tenant_id' in scoped['policies'][0][5]
    validations = after['tables'].pop('hypermesh_model_validations')
    assert validations['rls'] == [True, True]
    index = dict(validations['indexes'])['ix_hm_validation_planned_device']
    assert '(tenant_id, lab_device_id, created_at, expires_at)' in index
    assert "'planned'::text" in index
    assert {c[0] for c in validations['columns']} == {
        'id', 'tenant_id', 'owner_sub', 'revision_id', 'request_id', 'profile_id',
        'target', 'target_sha256', 'lab_job_id', 'lab_device_id', 'state',
        'evidence', 'created_at', 'expires_at',
    }
    assert len(validations['policies']) == 1
    assert 'app.current_tenant_id' in validations['policies'][0][4]
    assert 'app.current_tenant_id' in validations['policies'][0][5]
    budget = after['tables'].pop('hypermesh_model_account_budgets')
    assert {c[0] for c in budget['columns']} == {'account', 'reserved_entries'}
    assert any(c[1] == 'p' and c[2] == 'PRIMARY KEY (account)' for c in budget['constraints'])
    assert not budget['policies']  # global operational count contains no tenant data
    storage_health = after['tables'].pop('hypermesh_model_storage_health')
    assert storage_health['rls'] == [True, True]
    assert {c[0] for c in storage_health['columns']} == {'tenant_id', 'account', 'observed_at', 'physical_bytes', 'version_count', 'queue_age_seconds', 'janitor_at', 'healthy'}
    assert len(storage_health['policies']) == 1
    callbacks = after['tables'].pop('hypermesh_payment_callback_claims')
    assert callbacks['rls'] == [True, True]
    assert {c[0] for c in callbacks['columns']} == {'tenant_id', 'billing_record_id', 'token', 'expires_at'}
    assert len(callbacks['policies']) == 1
    assert 'app.current_tenant_id' in callbacks['policies'][0][4]
    assert 'app.current_tenant_id' in callbacks['policies'][0][5]
    assert any(c[1] == 'p' and c[2] == 'PRIMARY KEY (tenant_id, billing_record_id)' for c in callbacks['constraints'])
    claims = after['tables'].pop('hypermesh_model_poll_claims')
    assert claims['rls'] == [True, True]
    assert {c[0] for c in claims['columns']} == {'tenant_id', 'device_id', 'token', 'expires_at'}
    assert len(claims['policies']) == 1
    assert 'app.current_tenant_id' in claims['policies'][0][4]
    assert 'app.current_tenant_id' in claims['policies'][0][5]
    assert any(c[1] == 'p' and c[2] == 'PRIMARY KEY (tenant_id, device_id)' for c in claims['constraints'])
    revisions = after['tables'].pop('hypermesh_model_revisions')
    assert revisions['rls'] == [True, True]
    assert {c[0] for c in revisions['columns']} == {
        'id', 'tenant_id', 'owner_sub', 'request_id', 'name', 'license', 'size_bytes',
        'state', 'manifest', 'storage_account', 'storage_container', 'sealed_files',
        'expires_at', 'created_at', 'sealed_at', 'scan_evidence', 'scan_state',
        'inspection', 'inspection_claim_id', 'inspection_claim_until', 'inspection_failures',
        'revoked_at', 'delete_requested_at', 'retain_until', 'retention_hold', 'lifecycle_audit', 'cleanup_claim_until',
    }
    guard = after['functions'].pop('hm_guard_model_revision_delete()')
    assert "OLD.state <> 'deleted'" in guard['definition']
    assert 'RAISE EXCEPTION' in guard['definition']
    assert [(t[0], 'BEFORE DELETE ON public.hypermesh_model_revisions' in t[1]) for t in revisions['triggers']] == [
        ('hm_model_revision_delete_guard', True),
    ]
    revisions['triggers'] = []
    assert len(revisions['policies']) == 1
    assert 'app.current_tenant_id' in revisions['policies'][0][4]
    assert 'app.current_tenant_id' in revisions['policies'][0][5]
    sites = after['tables'].pop('hypermesh_sites')
    assert sites['rls'] == [True, True]
    assert [(c[0], c[1], c[2]) for c in sites['columns']] == [
        ('tenant_id', 'uuid', True),
        ('site_id', 'character varying(128)', True),
        ('owner_org', 'uuid', False),
        ('created_at', 'timestamp with time zone', True),
    ]
    assert any(c[1] == 'p' and c[2] == 'PRIMARY KEY (tenant_id, site_id)' for c in sites['constraints'])
    assert len(sites['policies']) == 4
    flags = after['tables'].pop('hypermesh_safety_flags')
    assert flags['rls'] == [True, True]
    assert [(c[0], c[1], c[2]) for c in flags['columns']][:4] == [
        ('id', 'uuid', True),
        ('tenant_id', 'uuid', True),
        ('gateway_id', 'uuid', True),
        ('lease_id', 'uuid', True),
    ]
    assert len(flags['policies']) == 6
    assert any('app.safety_flag_retention' in str(policy) for policy in flags['policies'])
    tokens = expected['tables']['hypermesh_site_tokens']
    tokens['policies'].append([
        'site_token_lookup_by_hash', 'r', True, ['PUBLIC'],
        "((secret_hash)::text = NULLIF(current_setting('app.site_token_hash'::text, true), ''::text))",
        None,
    ])
    tokens['policies'].sort(key=lambda row: row[0])
    expected['tables']['hypermesh_leases']['columns'].extend([
        ['payment_amount_atoms', 'bigint', False, None, '', '', None],
        ['payment_test_credit_available', 'boolean', True, 'false', '', '', None],
        ['close_requested_at', 'timestamp with time zone', False, None, '', '', None],
        ['private_model', 'jsonb', False, None, '', '', None],
        ['offer_request_sha256', 'character varying(64)', False, None, '', '', '"default"'],
    ])
    # Explicitly validate the additive protection registry before comparing the
    # remaining schema with the frozen baseline. Neither baseline is rewritten.
    expected['tables']['hypermesh_leases']['columns'].extend([
        ['protection_policy_version', 'integer', True, '1', '', '', None],
        ['protection_requirements', 'jsonb', True, "'[]'::jsonb", '', '', None],
        ['contract_until', 'timestamp with time zone', False, None, '', '', None],
        ['throughput_map_version', 'character varying(96)', False, None, '', '', '"default"'],
        ['processing_fee_policy', 'jsonb', False, None, '', '', None],
    ])
    approvals = after['tables'].pop('hypermesh_protection_approvals')
    assert approvals['rls'] == [True, True]
    assert [(c[0], c[1], c[2]) for c in approvals['columns']] == [
        ('id', 'uuid', True), ('tenant_id', 'uuid', True),
        ('device_id', 'uuid', True), ('mode', 'character varying(32)', True),
        ('binding', 'jsonb', True), ('evidence_sha256', 'character varying(64)', True),
        ('reviewed_by', 'uuid', True), ('observed_at', 'timestamp with time zone', True),
        ('reviewed_at', 'timestamp with time zone', True), ('expires_at', 'timestamp with time zone', True),
        ('revoked_at', 'timestamp with time zone', False), ('revoked_by', 'uuid', False),
        ('revocation_reason', 'character varying(256)', False),
    ]
    assert len(approvals['policies']) == 4
    assert all('app.current_tenant_id' in str(policy) for policy in approvals['policies'])
    assert any(index[0] == 'ix_hm_protection_device' and '(tenant_id, device_id, expires_at)' in index[1] for index in approvals['indexes'])
    assert {c[0] for c in approvals['constraints'] if c[1] == 'c'} == {
        'ck_hm_protection_mode', 'ck_hm_protection_window',
        'ck_hm_protection_digest', 'ck_hm_protection_revocation',
    }
    protection_function = after['functions'].pop('hm_protection_immutable()')
    assert 'NEW.protection_requirements <> OLD.protection_requirements' in protection_function['definition']
    assert 'OLD.revoked_at IS NOT NULL' in protection_function['definition']
    assert len(approvals['triggers']) == 1
    assert approvals['triggers'][0][0] == 'protection_immutable'
    assert approvals['triggers'][0][2] == 'O'
    leases = after['tables']['hypermesh_leases']
    protection_constraint = next(c for c in leases['constraints'] if c[0] == 'ck_hm_lease_protection')
    assert 'protection_policy_version = 1' in protection_constraint[2]
    assert 'physical_memory' in protection_constraint[2] and 'confidential_execution' in protection_constraint[2]
    leases['constraints'].remove(protection_constraint)
    protection_trigger = next(t for t in leases['triggers'] if t[0] == 'protection_immutable')
    assert 'BEFORE UPDATE ON public.hypermesh_leases' in protection_trigger[1]
    assert 'hm_protection_immutable()' in protection_trigger[1]
    assert protection_trigger[2] == 'O'
    leases['triggers'].remove(protection_trigger)
    pin_function = after['functions'].pop('hypermesh_private_lease_pin_immutable()')
    assert 'OLD.private_model IS NOT NULL' in pin_function['definition']
    assert 'NEW.private_model IS NULL OR NEW.private_model != OLD.private_model' in pin_function['definition']
    triggers = after['tables']['hypermesh_leases']['triggers']
    assert len(triggers) == 1
    assert triggers[0][0] == 'hypermesh_private_lease_pin_immutable'
    assert 'BEFORE UPDATE ON public.hypermesh_leases' in triggers[0][1]
    assert triggers[0][2] == 'O'
    after['tables']['hypermesh_leases']['triggers'] = []
    lease_indexes = expected['tables']['hypermesh_leases']['indexes']
    lease_indexes.append([
        'ix_hm_leases_tenant_live',
        "CREATE INDEX ix_hm_leases_tenant_live ON public.hypermesh_leases USING btree "
        "(tenant_id, status) WHERE ((status)::text = ANY ((ARRAY['starting'::character varying, "
        "'active'::character varying])::text[]))",
    ])
    lease_indexes.sort(key=lambda row: row[0])
    # Owner migration 0068: exact additive evidence columns on both adoption
    # paths. Retain the full comparison of existing types, RLS, grants and data.
    expected['tables']['hypermesh_devices']['columns'].extend([
        ['environment_changed_at', 'timestamp with time zone', False, None, '', '', None],
        ['observed_environment_hash', 'character varying(71)', False, None, '', '', '"default"'],
        ['certified_environment_hash', 'character varying(71)', False, None, '', '', '"default"'],
    ])
    expected['tables']['hypermesh_jobs']['columns'].extend([
        ['result_effects_completed_at', 'timestamp with time zone', False, None, '', '', None],
        ['environment_hash', 'character varying(71)', False, None, '', '', '"default"'],
    ])
    expected['tables']['hypermesh_scorecards']['columns'].extend([
        ['certification_job_id', 'uuid', False, None, '', '', None],
        ['environment_hash', 'character varying(71)', False, None, '', '', '"default"'],
    ])
    assert_source_subscription_delta(expected, after)
    assert after == expected


def assert_source_subscription_delta(before, after):
    subscriptions = after['tables']['controlplane_event_subscriptions']
    added = [column for column in subscriptions['columns'] if column[0] == 'source_service']
    assert len(added) == 1 and added[0][1:4] == ['text', False, None]
    subscriptions['columns'].remove(added[0])
    indexes = after['tables']['controlplane_events']['indexes']
    added = [index for index in indexes if index[0] == 'ix_controlplane_events_type_source_id']
    assert len(added) == 1
    assert "event_type, ((envelope ->> 'service'::text)), id" in added[0][1]
    indexes.remove(added[0])
    signature = ('register_controlplane_event_consumer(p_group text, p_event_types text[], '
                 'p_mode text, p_max_attempts integer, p_source_service text)')
    source_registration = after['functions'].pop(signature)
    definition = source_registration['definition']
    assert 'SECURITY DEFINER' in definition and "'pg_catalog', 'public', 'pg_temp'" in definition
    assert "e.envelope->>'service' = p_source_service" in definition
    assert 'source filter cannot change' in definition
    assert source_registration['grants'] == before['functions'][signature.replace(', p_source_service text', '')]['grants']
    for signature in (
        signature.replace(', p_source_service text', ''), 'deliver_controlplane_event()',
        'replay_controlplane_event_deliveries(p_group text, p_after_event_id bigint)',
    ):
        changed = after['functions'][signature]
        assert changed['grants'] == before['functions'][signature]['grants']
        if signature == 'deliver_controlplane_event()':
            assert "s.source_service = NEW.envelope->>'service'" in changed['definition']
        elif signature.startswith('replay_controlplane_event_deliveries'):
            assert changed['definition'].count("s.source_service = e.envelope->>'service'") == 2
        else:
            assert 'SELECT s.source_service INTO v_source' in changed['definition']
        after['functions'][signature] = before['functions'][signature]


def test_payout_subject_forward_migration_preserves_receipt_and_refuses_lossy_downgrade():
    from sqlalchemy.exc import IntegrityError

    with PostgresContainer("postgres:17.12-alpine@sha256:af0fdbc877fc571fd90e131fc083cd84b6ab35e2123a34192592c016cffb8428") as pg:
        url = normalize_sync_sqlalchemy_url(pg.get_connection_url())
        migrations.upgrade(url, baseline_only=True)
        engine = create_engine(url)
        tenant, org = uuid.uuid4(), uuid.uuid4()
        try:
            with engine.begin() as connection:
                command.upgrade(
                    migrations._config(CHAINS, "payment_service", connection),
                    "payment_service_0054_payout_addr",
                )
                connection.execute(
                    text(
                        "INSERT INTO tenants (id, name, is_active) VALUES (:id, 'subject-migration', true)"
                    ),
                    {"id": tenant},
                )
                connection.execute(
                    text("""INSERT INTO host_payout_addresses
                    (tenant_id, host_org_id, chain_id, address, verified_by_sub,
                     proof_audience, proof_message_hash, proof_signature_hash, verified_at)
                    VALUES (:tenant, :org, 84532, :address, :subject, 'test', :hash, :hash, now())"""),
                    {
                        "tenant": tenant,
                        "org": org,
                        "address": "0x" + "a" * 40,
                        "subject": "h" * 256,
                        "hash": "b" * 64,
                    },
                )
            migrations.upgrade(url, chains=["payment_service"])
            with engine.begin() as connection:
                assert (
                    connection.execute(
                        text("SELECT verified_by_sub FROM host_payout_addresses")
                    ).scalar_one()
                    == "h" * 256
                )
                connection.execute(
                    text("UPDATE host_payout_addresses SET verified_by_sub=:subject"),
                    {"subject": "h" * 512},
                )
            with pytest.raises(IntegrityError), engine.begin() as connection:
                command.downgrade(
                    migrations._config(CHAINS, "payment_service", connection),
                    "payment_service_0054_payout_addr",
                )
            assert (
                migrations.current_heads(url)["payment_service"]
                == migrations.chain_heads()["payment_service"]
            )
            with engine.connect() as connection:
                assert (
                    connection.execute(
                        text("SELECT verified_by_sub FROM host_payout_addresses")
                    ).scalar_one()
                    == "h" * 512
                )
        finally:
            engine.dispose()


def assert_subject_scope_delta(before, after):
    old = dict(before["tables"]["users"]["indexes"])
    new = dict(after["tables"]["users"]["indexes"])
    assert old.pop("ix_users_keycloak_sub_unique") == (
        "CREATE UNIQUE INDEX ix_users_keycloak_sub_unique ON public.users "
        "USING btree (keycloak_sub) WHERE (keycloak_sub IS NOT NULL)"
    )
    assert new.pop("uq_users_platform_keycloak_sub") == (
        "CREATE UNIQUE INDEX uq_users_platform_keycloak_sub ON public.users "
        "USING btree (keycloak_sub) WHERE ((tenant_id IS NULL) AND (keycloak_sub IS NOT NULL))"
    )
    assert new.pop("uq_users_tenant_keycloak_sub") == (
        "CREATE UNIQUE INDEX uq_users_tenant_keycloak_sub ON public.users "
        "USING btree (tenant_id, keycloak_sub) WHERE ((tenant_id IS NOT NULL) AND (keycloak_sub IS NOT NULL))"
    )
    assert old == new
    # Other schema fields still compare exactly in the existing delta check.
    after["tables"]["users"]["indexes"] = before["tables"]["users"]["indexes"]


def assert_journal_schema_delta(after):
    assert_control_proof_schema_delta(after)
    bank = after["tables"].pop("connect_bank_approvals")
    assert bank["rls"] == [True, True]
    assert {policy[0] for policy in bank["policies"]} == {"bank_approval_select", "bank_approval_insert"}
    assert all("app.current_tenant_id" in str(policy) for policy in bank["policies"])
    assert {trigger[0] for trigger in bank["triggers"]} == {
        "connect_bank_approvals_update", "connect_bank_approvals_delete", "connect_bank_approvals_truncate",
    }
    assert {column[0] for column in bank["columns"]} == {
        "id", "tenant_id", "host_org_id", "enrollment_attempt_id", "account_id", "platform_id",
        "bank_id", "owner_sub", "member_id", "epoch", "policy_hashes", "bank_observation",
        "second_factor_at", "approved_at",
    }
    ended = after["tables"].pop("connect_ended_sessions")
    assert ended["rls"] == [True, True]
    assert {column[0] for column in ended["columns"]} == {"session_key", "ended_at"}
    assert {p[0] for p in ended["policies"]} == {"ended_session_select", "ended_session_insert", "ended_session_cleanup"}
    assert {t[0] for t in ended["triggers"]} == {"connect_ended_sessions_update", "connect_ended_sessions_truncate"}
    for table in ("connect_access_states", "connect_access_grants", "connect_access_results"):
        access = after["tables"].pop(table)
        assert access["rls"] == [True, True]
        assert all("app.current_tenant_id" in str(policy) for policy in access["policies"])
        assert {trigger[0] for trigger in access["triggers"]} == ({table + "_delete", table + "_truncate"} | ({table + "_update"} if table != "connect_access_states" else {"connect_access_epoch"}))
        assert "client_secret" not in {column[0] for column in access["columns"]}
    for function in ("connect_access_legacy()", "connect_access_epoch()"):
        assert after["functions"].pop(function)
    assert "usdc_deposit_addresses_hd_index_seq" not in after["sequences"]
    for table in ("connect_recipient_accounts", "payer_mismatch_accounts", "billing_tax_orders", "billing_tax_calculations"):
        assert after["tables"].pop(table)["rls"] == [True, True]
    for function in ("connect_recipient_progress_only()", "connect_recipient_immutable()", "tax_history_retained()", "tax_order_binding()", "tax_calculation_progress()"):
        assert after["functions"].pop(function)


def assert_control_proof_schema_delta(after):
    proofs = after["tables"].pop("connect_control_proofs")
    assert proofs["rls"] == [True, True]
    assert [(c[0], c[1], c[2]) for c in proofs["columns"]] == [
        ("id", "uuid", True), ("tenant_id", "uuid", True),
        ("host_org_id", "uuid", True), ("enrollment_attempt_id", "uuid", True),
        ("account_id", "character varying(255)", True),
        ("bank_id", "character varying(255)", True),
        ("owner_sub", "character varying(512)", True),
        ("challenge_nonce", "character varying(64)", True),
        ("ownership_snapshot", "jsonb", True),
        ("created_at", "timestamp with time zone", True),
        ("expires_at", "timestamp with time zone", True),
        ("report", "jsonb", False),
        ("accepted_at", "timestamp with time zone", False),
    ]
    constraints = {row[0]: row[2] for row in proofs["constraints"]}
    assert set(constraints) == {
        "connect_control_proofs_pkey", "connect_control_proofs_tenant_id_fkey",
        "uq_control_nonce", "ck_control_nonce", "ck_control_owner",
        "ck_control_account", "ck_control_bank", "ck_control_lifetime", "ck_control_accepted",
    }
    assert constraints["uq_control_nonce"] == "UNIQUE (challenge_nonce)"
    assert "REFERENCES tenants(id) ON DELETE RESTRICT" in constraints["connect_control_proofs_tenant_id_fkey"]
    assert "accepted_at IS NOT NULL" in constraints["ck_control_accepted"]
    assert "expires_at > created_at" in constraints["ck_control_lifetime"]
    assert len(proofs["policies"]) == 4
    assert {p[0] for p in proofs["policies"]} == {
        "control_proof_select", "control_proof_insert", "control_proof_update", "control_proof_delete",
    }
    assert all("app.current_tenant_id" in str(p) for p in proofs["policies"])
    assert {t[0] for t in proofs["triggers"]} == {
        "control_proof_update", "control_proof_delete", "control_proof_truncate",
    }
    for name, definition, enabled in proofs["triggers"]:
        assert enabled == "O"
        if name == "control_proof_update":
            assert "BEFORE UPDATE" in definition and "control_proof_once()" in definition
        else:
            assert "connect_recipient_immutable()" in definition
            assert ("BEFORE DELETE" if name == "control_proof_delete" else "BEFORE TRUNCATE") in definition
    guard = after["functions"].pop("control_proof_once()")
    assert "OLD.report IS NOT NULL OR NEW.report IS NULL OR NEW.accepted_at IS NULL" in guard["definition"]
    assert "IS DISTINCT FROM" in guard["definition"]
    assert "RAISE EXCEPTION" in guard["definition"]
