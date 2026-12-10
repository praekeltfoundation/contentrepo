# Django and Wagtail upgrade plan

## Goal

Upgrade the application from:

- Django 4.2.x
- Wagtail 5.2.6

to:

- Django 5.2.19
- Wagtail 7.4.4 LTS

The final target is compatible: Wagtail 7.4 supports Django 5.2 and Python 3.10+.
Django 5.2 supports PostgreSQL 14+, which matches the CI PostgreSQL version.

References:

- [Wagtail upgrade guidance](https://docs.wagtail.org/en/latest/releases/upgrading.html)
- [Wagtail/Django/Python compatibility table](https://docs.wagtail.org/en/latest/releases/upgrading.html#compatible-django-python-versions)
- [Wagtail 7.4 release notes](https://docs.wagtail.org/en/stable/releases/7.4.html)
- [Wagtail 7.4.4 release notes](https://docs.wagtail.org/en/stable/releases/7.4.4.html)
- [Django 5.2 release notes](https://docs.djangoproject.com/en/5.2/releases/5.2/)
- [Django 5.2.19 security release](https://docs.djangoproject.com/en/5.2/releases/5.2.19/)

## Current repository facts

- The project uses Python and uv.
- `pyproject.toml` currently constrains Wagtail to `<5.3` and Django to `<4.3`.
- `uv.lock` currently resolves Django 4.2.30 and Wagtail 5.2.6.
- `pyproject.toml` also pins old versions through `tool.uv.constraint-dependencies`.
- The application has substantial Wagtail customisation:
  - custom page and snippet models;
  - StreamField blocks and custom validation;
  - Wagtail API v2 serializers and viewsets;
  - custom admin views, reports, choosers, panels, hooks, bulk actions, and templates;
  - `wagtail-modeladmin` usage;
  - content import/export functionality;
  - Wagtail media and image/document handling.
- The current test baseline is `582 passed, 8 xfailed`.
- The current test run reports a Wagtail deprecation warning for
  `register_page_listing_buttons`: `home.wagtail_hooks.get_import_content_button`
  still accepts `page_perms` instead of the newer `user` argument.
- Docker currently runs migrations from the Gunicorn entrypoint. This is manageable
  for a single-container cutover but is not ideal for concurrent rolling starts.
- Static files use manifest storage and are collected during the Docker build.

## Recommended release strategy

Development should proceed through compatibility checkpoints. Production does not
need a separate deployment for every intermediate framework version: once the final
state has been tested, it can be deployed as one controlled release.

However, the production cutover must be treated as a schema-changing deployment,
with a backup, a controlled migration run, a short maintenance window or drained
traffic period, and a tested rollback plan.

## Upgrade sequence

### Phase 0: Baseline and preparation

Create an upgrade branch and record the current state.

```sh
uv sync --locked --dev
uv run pytest -q
uv run ruff check .
uv run ruff format --check .
uv run ty check
uv run ./manage.py check --deploy
uv run ./manage.py showmigrations
```

Production database and version: Postgres 16

Also capture:

- the current Wagtail page tree, locales, users, groups, permissions, collections,
  images, documents, redirects, revisions, workflows, and scheduled publishing;
- current API response samples;
- current import/export fixtures and representative content;
- the current Docker image and deployment manifest for rollback.

Before the first framework upgrade, fix project-owned deprecation warnings with
warnings enabled:

```sh
PYTHONWARNINGS=always uv run pytest -q --no-cov
```

In particular, update `get_import_content_button` to the current
`register_page_listing_buttons` hook signature and add a regression test for the
custom import button.

### Phase 1: Incremental Wagtail upgrades on Django 4.2

Upgrade Wagtail feature releases one checkpoint at a time. At each checkpoint:

1. Read that release's upgrade considerations.
2. Update the dependency constraints and lockfile.
3. Run `makemigrations --check` and inspect any model changes.
4. Run Wagtail/Django system checks.
5. Run the complete test suite.
6. Resolve deprecation warnings before proceeding.
7. Perform manual admin and editor smoke tests.

The useful checkpoints are:

#### 1A. Wagtail 6.0

Stay on Django 4.2. Check the Wagtail 6.0 changes affecting snippets,
`ModelViewSet`/`SnippetViewSet`, slug widgets, and custom admin code.

Wagtail 6 removes the old built-in `wagtail.contrib.modeladmin` namespace. This
application already depends on the external `wagtail-modeladmin` package, so update
project imports to `wagtail_modeladmin` at this checkpoint. The package can remain
at its existing compatible version for this first checkpoint; upgrade it to the
Wagtail-7-compatible release line later.

Review report views as well: Wagtail 6 changes the queryset returned by
`ReportView.filter_queryset`, so custom report code must not assume the older
tuple-shaped return value.

#### 1B. Wagtail 6.1 and 6.2

Stay on Django 4.2. Review renamed document/password settings, chooser and
StreamField changes, admin template changes, and custom JavaScript integrations.

#### 1C. Wagtail 6.3 LTS

Stay on Django 4.2. This is the first useful dependency checkpoint because the
compatible companion packages become available here.

Upgrade the companion packages at this point:

- `wagtail-content-import` to a `0.13.x` release supporting Wagtail 6.3;
- `wagtailmedia` to `0.16.x` or `0.17.x`;
- `wagtail-modeladmin` to `2.1.x` or `2.2.x`.

Test all import/export and media functionality immediately after these package
changes. Do not change the Django major version in this phase.

#### 1D. Wagtail 6.4, 7.0, 7.1, 7.2, and 7.3

Continue on Django 4.2, using one branch/checkpoint per Wagtail feature release.
Wagtail 7.3 still supports Django 4.2.

At Wagtail 7.0 or later, move `wagtail-modeladmin` to the Wagtail-7-compatible
release line, currently `2.3.x` or newer. Confirm the exact version against its
release metadata and the lockfile.

Use the latest `wagtail-content-import` and `wagtailmedia` versions that still
support Django 4.2 while the application remains on Wagtail 7.3. Do not yet use
the releases that require Django 5.2.

At the Wagtail 7.3 checkpoint, the application should be running the final
pre-Django-upgrade code and dependency shape.

### Phase 2: Django 4.2 to 5.2

Upgrade Django separately while remaining on Wagtail 7.3.

Update:

- the Django version range in `pyproject.toml`;
- the uv constraint pin;
- `uv.lock`;
- any Django-specific development or typing dependencies if resolution requires it.

Review Django 5.0, 5.1, and 5.2 release notes, not only the 5.2 notes. Django's upgrade guidance requires checking backwards-incompatible changes and deprecations for every final release after the current version.

Application-specific checks include:

- PostgreSQL 14+ in every environment;
- custom forms, widgets, middleware, URL configuration, and authentication;
- cache and session behavior;
- API content negotiation and caching;
- file uploads and multipart handling;
- email construction and delivery;
- database queries, constraints, and custom SQL;
- warnings from Django and third-party packages.

Run the complete test suite and manual smoke tests with Wagtail 7.3/Django 5.2.

### Phase 3: Wagtail 7.4.4 and final companion packages

Once Django 5.2 is working on Wagtail 7.3, upgrade Wagtail to 7.4.4.

At this point upgrade the companion packages to the final compatible releases,
subject to a fresh uv resolution:

- `wagtail-content-import` around `0.13.3`;
- `wagtailmedia` around `0.18.1` or newer;
- `wagtail-modeladmin` around `2.4.x`/`2.5.x`.

The old constraints and exact pins must be updated or removed, including:

```toml
[tool.uv]
constraint-dependencies = [
    "wagtail==5.2.6",
    "wagtail-modeladmin==2.0.0",
    "wagtailmedia==0.15.1",
]
```

Do not copy these example package versions blindly. Resolve the exact versions
available at implementation time, then commit the resulting `uv.lock`.

Review the Wagtail 7.4 changes especially closely:

- Django 4.2 support is removed;
- StreamField block rendering gains `w-block-*` CSS classes while legacy classes
  remain temporarily;
- draft StreamField validation is deferred by default;
- custom content-checker and admin customisation APIs have changed terminology;
- admin JavaScript and CSS have changed;
- Wagtail 7.4.4 contains security fixes affecting permissions, collection privacy,
  XLSX export, Pages admin API restrictions, and third-party rich-text editors.

Run `collectstatic` and verify that the generated manifest is present in the image.
Clear browser caches during manual admin testing.

## Code and behaviour review checklist

### Wagtail customisation

- Custom hooks and hook signatures.
- `wagtail_modeladmin` views, filters, list displays, templates, and URLs.
- Custom chooser viewsets and chooser templates.
- Custom panels and `Panel.BoundPanel` implementations.
- Custom reports, menu items, listing buttons, and bulk actions.
- Custom admin base/login/home templates.
- Any use of undocumented Wagtail template tags or internal imports.
- Any custom JavaScript depending on Wagtail globals or DOM structure.

### Models, StreamField, and migrations

- Run `makemigrations --check` at every checkpoint.
- Inspect, do not blindly discard, generated migrations.
- Test old production data, not only a fresh database.
- Test page revisions, publishing, scheduling, workflows, copy/move, translations,
  locales, and permissions.
- Test every custom StreamField block, including invalid draft saves and publishing.
- Verify templates and CSS using both old and new StreamField class names.
- Check page tree integrity, collection permissions, and reference/index behavior.

### APIs and imports

- Compare representative Wagtail API v2 responses before and after the upgrade.
- Test authentication, pagination, filtering, ordering, detail URLs, images,
  documents, media, and custom serializers.
- Test content import, content export, ordered content sets, assessments, WhatsApp
  templates, CSV/XLSX files, and error reporting.
- Test all custom management commands against a database copy.

### Storage and deployment

- Test local media storage and S3-backed media storage.
- Test image rendition generation and document serving.
- Verify `STATIC_ROOT`, manifest files, WhiteNoise, and cache headers.
- Run the production Docker build with the final lockfile.
- Run `django-admin check --deploy` with production-like settings.
- Verify health checks, logs, Sentry integration, Redis connectivity, and database
  connection pooling/timeouts.

## Testing matrix

At minimum, test these combinations during the upgrade:

| Checkpoint | Django | Wagtail | Purpose |
|---|---:|---:|---|
| Baseline | 4.2 | 5.2.6 | Confirm current behavior |
| Dependency transition | 4.2 | 6.3 | Validate companion-package transition |
| Pre-Django final | 4.2 | 7.3 | Validate Wagtail 7 behavior before Django changes |
| Django transition | 5.2.19 | 7.3 | Isolate Django upgrade issues |
| Final candidate | 5.2.19 | 7.4.4 | Release candidate |

For each checkpoint run:

```sh
uv sync --locked --dev
uv run ./manage.py check
uv run ./manage.py makemigrations --check --dry-run
uv run pytest -vv
uv run ruff format --check .
uv run ruff check .
uv run ty check
```

Also build the Docker image and test it against a restored database backup.

## Production cutover

The final state can be deployed in one controlled release after the final
candidate has passed staging and production-data tests.

### Before the cutover

- Announce a maintenance window or drain traffic.
- Stop background jobs and scheduled tasks that write content.
- Take a database backup and verify it can be restored.
- Back up media/content storage according to the production storage design.
- Keep the previous application image and lockfile available.
- Build and scan the final Docker image.
- Confirm the migration plan and expected duration.
- Confirm that only one migration process will run.

### During the cutover

1. Scale the application to one container, or stop the old application containers.
2. Run migrations once as a dedicated migration job where possible.
3. If the existing entrypoint is used, ensure only one container starts it.
4. Start the final application image.
5. Run smoke tests before restoring normal traffic.
6. Re-enable background jobs and normal scaling only after validation succeeds.

Running one container mitigates concurrent migration races. It does not eliminate
the need for a backup, because application-image rollback does not automatically
reverse database migrations.

### Production smoke tests

- Admin login and logout.
- Page listing, editing, preview, publishing, scheduling, copy, move, and delete.
- Snippet listing and editing.
- Images, documents, media, renditions, and downloads.
- Content imports and exports.
- API authentication and representative v2 endpoints.
- Locale and translation behavior.
- Permissions, collections, groups, and private content.
- Static assets and browser cache behavior.
- Redis-backed cache/session behavior.
- Error reporting and application logs.

## Rollback plan

Rollback must distinguish between application rollback and database rollback.

- If the application starts but a feature is broken, revert to the previous image
  only if the database schema remains compatible.
- If migrations fail or data is changed incompatibly, stop the application and
  restore the verified database backup according to the production runbook.
- Restore media/content backups if the failed release modified stored files.
- Do not run `git reset --hard` or destroy the production database as an ad-hoc
  rollback procedure.
- Record which migrations completed before attempting recovery.

## Completion criteria

The upgrade is ready for production when:

- all dependency constraints and `uv.lock` resolve to the intended versions;
- no project-owned Wagtail/Django deprecation warnings remain;
- the full test suite passes, with only documented expected xfails;
- formatting, linting, and type checks pass;
- migrations apply successfully to a restored production backup;
- the final Docker image builds and starts successfully;
- admin, editor, import/export, API, media, storage, and permission smoke tests pass;
- the production cutover and rollback procedures have been rehearsed;
- database and content backups have been verified;
- the previous production image remains available for recovery.

