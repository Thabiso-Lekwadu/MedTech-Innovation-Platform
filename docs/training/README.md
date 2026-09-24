# ColdProof SA training library

Everything needed to train people on ColdProof SA. The same files open inside
the platform from **Help & training** (top right, every role), so the printed
copy and the on-screen copy are always the same text.

## Manuals, by role

- `MANUAL_CLINICAL_USER.md`: nurses and anyone who looks after a fridge. Signing
  in, reading the monitor, recording stock in and out, what to do when warned.
- `MANUAL_MANAGER.md`: facility managers and pharmacists in charge. Authenticator
  app, training gates, registering and retiring appliances, daily routine.
- `MANUAL_ADMINISTRATOR.md`: whoever runs the installation. Users, audit trail,
  System and Data tabs, backups, keys, hosting.

Read in order: a Manager reads the Clinical User manual first, an Administrator
reads all three.

## Training guides, behind the training gates

Managers must confirm training before first use of these two tabs. Each gate
links to its guide.

- `TRAINING_INTERRUPTION_SIMULATOR.md`, about 30 minutes.
- `TRAINING_DISPATCH_AND_ROUTING.md`, about 40 minutes.

Each has learning outcomes, step-by-step use, a worked example, practice runs
and a five-question knowledge check with answers.

## Forms (`forms/`)

Word to fill in on a computer, PDF to print.

- `ColdProof_SA_Training_Record_and_Signoff`: one per person. Material
  completed, practice runs observed, knowledge check scores, and signatures of
  the trainee, trainer and facility manager.
- `ColdProof_SA_Competency_Checklist`: the assessor watches each task being
  done on the platform, per role.
- `ColdProof_SA_Training_Attendance_Register`: one per session.
- `ColdProof_SA_Action_Request_Form`: the paper version of an action request,
  for when the platform is down. Protect the stock first, then fill it in, and
  enter it on the platform as soon as it is back.

## Personal information on the forms

Every form carries a short POPIA notice. The forms no longer ask for staff
numbers. Keep completed forms in the facility's training file, for the period
your records policy sets, and let only the people who manage training see
them. See `docs/POPIA.md`.

## How the paper and the platform fit together

The platform records each Manager's on-screen confirmation, with the time and
the statement version (visible to Administrators on the Data tab, table
`accounts_trainingacknowledgement`). It cannot check that training happened.
The signed training record is the facility's evidence that it did. Keep both.

When a guide's content changes, its version date changes too, and Managers are
asked to confirm again.
