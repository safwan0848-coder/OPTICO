# Prescription permissions (v1)

Prescription history is clinical data. Access is **not** derived from customer
read/write access, staff role, or Super Admin status. Two Django model
permissions are checked explicitly by the API:

| Permission codename | Grants | Endpoint behavior |
| --- | --- | --- |
| `core.view_prescription` | Read optical history | `GET /api/prescriptions/` and `GET /api/prescriptions/<id>/` |
| `core.add_prescription` | Record a new prescription version | `POST /api/prescriptions/` |

Both permissions are created automatically by Django for the `Prescription`
model in migration `0008_prescription_history`. The authenticated user payload
from `/auth/login/` and `/auth/me/` exposes `can_view_prescriptions` and
`can_record_prescriptions` so the UI can hide unsupported actions. These flags
are advisory only; the API checks the permissions again on every request.

Assign them directly to a user through Django Admin
(`Users → user → User permissions`) or with the shell:

```python
from django.contrib.auth.models import Permission
from core.models import User

user = User.objects.get(email="optometrist@example.com")
permissions = Permission.objects.filter(
    codename__in=["view_prescription", "add_prescription"]
)
user.user_permissions.add(*permissions)
```

Explicit group assignment also works. The API deliberately ignores Django's
`has_perm()` superuser shortcut: even a Super Admin must be granted these
permissions directly or through a group. Do not rely on `CanManageCustomers`,
`role`, or `is_superuser` to grant optical access.

## Branch scope

Reads and writes are scoped by the authenticated user's branch assignment:

- Branch users with the relevant permission can read and record prescriptions
  only at their assigned branch. They cannot override the branch in a request.
- Super Admin accounts still need the explicit permission. They can read all
  branches, but must name an active branch when recording a prescription.
- A correction must reference a prior prescription for the same customer and
  within the caller's authorized branch scope. Corrections never overwrite
  the original values.

## Open validation decisions

The following are not decided in `docs/MVP-v4.md` and are **not** enforced as
rules in v1:

- whether ADD and PD are mandatory for every prescription;
- whether AXIS is required when CYL is non-zero (the documented 0–180° range
  is validated when AXIS is present);
- whether future prescription dates should be rejected.

Blank optical values are stored as `NULL`; an explicit zero is stored as
`0`, so blank and zero remain distinguishable.
