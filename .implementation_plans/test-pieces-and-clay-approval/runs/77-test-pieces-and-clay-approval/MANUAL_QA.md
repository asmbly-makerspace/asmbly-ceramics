# Manual QA: Test pieces and clay approval

Manual acceptance steps for `claude/admiring-allen-mxvnn4`, organized by story so each
check maps back to an issue (#77, #78, #79).

> **Automated coverage** already passed the integration gate: 4473 tests passed and 3
> failed, coverage 99.44% (the floor is in `pyproject.toml`). The 3 failures are the
> `[awk]` cases of `tests/repo/test_offshore_guardrails.py`, known in the container the
> gate ran in (#68). `ruff`, `mypy` and `cfn-lint` are clean. `sam validate` and
> `sam build` were not run there; CI runs them. The domain's rules are tested against
> the in-memory fakes. The steps below cover what a person should confirm on a phone and
> in the console.

**When to run these.** The maintainer has asked for the merge as soon as the checks are
green, and a merge deploys stage and then prod with no pause. So run these on stage, or
locally for the form, before the merge if there is time, and on stage after it. Don't
run them on prod.

## Prerequisites

- Where: stage, `https://ceramics-stage.asmbly.org` (the form) and
  `https://ceramics-stage.asmbly.org/console`, once the merge's **Deploy** run and its
  smoke tests have passed. Stage needs
  [the bootstrap runbook](../../../../docs/runbooks/aws-bootstrap.md) finished; if it
  isn't, only the form can be tried, locally.
- Locally (the form and its ID page only, on the in-memory fakes, no email sent, no
  console): `uv run uvicorn asmbly_ceramics.web.local:app --reload`, then
  `http://127.0.0.1:8000/` in a phone-sized window.
- Before the merge: ceramics staff have been told that the form will ask "This is a
  test", what the "Test" tag means, that test pieces go in a drop-off of their own, and
  where to correct a wrong tick.
- Accounts: a staff account in the `ceramics` group, and one that can sign in but is
  outside it. No account for the public form.
- Data: a kiln, a bisque and a glaze firing type and at least one clay body (Settings).
  Drop-offs are made with the form in the steps.
- Made-up details only: a name like "Test Potter", your own inbox for the emails you
  want to read, and test photos you took for the purpose, never a member's. The form
  takes 3 drop-offs per address in 24 hours and 10 submissions per device in 10 minutes,
  so spread the drop-offs across inboxes or days.
- Devices: a phone (the form is used there) and a desktop browser for the console.

Below, the drop-offs are called **A** (a test with a note), **B** (not a test) and **C**
(a test with no note). Write down their `AC-` numbers.

---

## #77: Say a drop-off is a test, and what is being tested (phases 1, 2)

### The form (phone)

1. Open the form → after the glaze type and before the photos there is an unticked
   checkbox "This is a test", with the hint "Tick this if you're trying something out,
   like a new glaze or clay. It covers every piece in this drop-off, so drop off test
   pieces separately." No "What are you testing?" box shows.
2. Tick it → a box "What are you testing? (optional)" appears, with the hint "Staff keep
   this note, so leave out names and contact details."
3. Type a note, untick, then tick again → the box hides, then shows with the text still
   there.
4. Paste more than 500 characters into the box → it keeps only the first 500.
5. Fill in the whole form with photos, tick the box, put a made-up email address at
   `example.org` in the note, and press Submit → the form comes back with "Leave out
   email addresses and phone numbers: staff keep this note. If you typed temperatures,
   add units, like 200 F." beside the box and in the error summary. The tick, every
   value, the note and the photos are still there, and no ID is given.
6. Change the note to a made-up ten-digit phone number using 555, grouped 3-3-4, and
   submit → the same message, and no ID.
7. Change the note to "New glaze over white, cone readings wanted" and submit (**A**) →
   the ID page shows "Test: Yes" and not the note.
8. Open A's "We received your drop-off" email → it has a "Test" row saying "Yes" and no
   note anywhere.
9. Make a drop-off with the box unticked (**B**) → neither the ID page nor the email has
   a "Test" row.
10. Start a new form, tick the box, type a note, untick, and submit (**B** may be this
    one) → no "Test" row; in the console the drop-off has no tag and its Test section
    says "Test: No".
11. Make a drop-off with the box ticked and the note empty (**C**) → it is accepted and
    the ID page says "Test: Yes".
12. Tick the box, type a note, go to another page and press Back → if the tick is
    restored, the box shows with its text.
13. Try to add a seventh photo, then a photo over 10 MB → the form refuses each, as it
    did before this change.

### The console

14. Open `/console` → A and C have a "Test" tag beside their ID; B has none. The note
    doesn't show in the list.
15. Under "Find a drop-off", search A's ID → the result has the tag.
16. Open A's page → the tag is in the heading, and the "Test" section shows "Test: Yes"
    and "What is being tested" with the note as plain text. C's says "No note".
17. On Loads, start a load (not a test firing) → in its waiting list A and C have the
    tag.
18. Search for A by ID on the load's page → the found row has the tag. Add A and B → in
    "In L-…", A has the tag and its note on a row under it; B has neither. The load is
    not marked as a test firing.
19. Start a load with "This is a test firing" ticked and add a waiting drop-off that is
    not a test → it gets no "Test" tag, on the load or on its page.
20. Repeat steps 14, 16 and 18 on the phone → the tag and note wrap, and no page is wider
    than the screen.
21. Mark A's load fired → the "Ready for pickup" email doesn't mention the test or the
    note. A still shows its tag and note.
22. Open Weekly counts → test drop-offs are counted like any other.
23. Make another test drop-off with a note, open it and press "Delete AC-…" → the panel
    says the note of what is being tested is deleted too, and "Only for a drop-off made
    by mistake or only to try the form, never for real test pieces." Type its ID and
    confirm → its Test section shows "Test: Yes" and no note.
24. Later, after a test drop-off has closed (its pickup window has passed and the 03:17
    close has run) → its page and its load still show the tag and note, with "Closed"
    for the name.

## #78: Staff correct a drop-off's test tick and its note (phase 3)

25. On a waiting test drop-off's page, press Edit in the Test section → the section
    becomes a form: "This is a test", "What is being tested (optional)", Save and
    Cancel. With a note stored, a hint says "Unticking this deletes the note when you
    save".
26. Change the text and press Cancel → the stored note is unchanged.
27. Edit, change the note and Save → the section says "AC-…'s test details are saved. No
    one was emailed.", shows the new note and "Changed by <your username>, <date>". No
    new email is listed or received.
28. Edit a drop-off that isn't a test, tick the box, add a note and Save → the tag
    appears in the waiting list and on its page.
29. Edit it again, untick and Save → the note is gone and so is the tag.
30. Edit, put a made-up email address at `example.org` in the note and Save → the refusal
    shows beside the note, what you typed is kept, and nothing is stored.
31. Open the same drop-off's Edit form in two tabs. Save a change in the first, then a
    different one in the second → the second says "AC-… changed while you were looking.
    Check it and try again.", shows "What is saved now:" above your text, and nothing is
    overwritten. Save again → it is stored.
32. Correct the tick or note on drop-offs that are in a loading load, in a fired load
    (A), rejected (use "Reject…"), and, if one exists, closed → each saves. A fired
    load's drop-offs still offer no other change, and no email is sent.
33. Open a deleted drop-off's page, and add `?edit=test` to its address → there is no
    Edit link and no form.
34. Signed in outside the `ceramics` group, open a drop-off's page with `?edit=test` →
    "You don't have access to the ceramics console. Ask the Facilities Manager to add
    you to the ceramics group." Signed out, the same address asks you to sign in.
35. Copy a drop-off photo's address from the console and open it signed out → you are not
    shown the photo.

## #79: Mark each clay body approved or not approved (phase 4)

36. Open Settings › Clay bodies → a "Status" column; every clay body listed before this
    change reads "Not set".
37. Press "Add clay body", type a made-up name, choose neither status and submit →
    "Choose Approved or Not approved.", the name is kept, and nothing is added.
38. Choose "Approved" and submit → the clay is listed as "Approved".
39. Press Edit on a clay body → "Now: <status>", radios "Approved" and "Not approved"
    (neither chosen for "Not set"), "Save status", Retire and Cancel. Choose "Not
    approved" and save → "Status saved." and the column reads "Not approved".
40. Open Settings › History → a line "Clay body <name>: Not set → Not approved" (and
    "Added clay body <name>: Approved" from step 38), with your username and the time.
41. Change the status of a clay body that a firing note already uses → it is allowed.
42. On a load, write a firing note → each clay body's tag box reads "<name> · Approved",
    "· Not approved" or "· Not set". Tag one that is not approved, give a ruling and save
    → it saves; the note's card shows the clay's name alone.
43. Open the notes search → the "Clay body" filter shows the same names with statuses.
44. Change that clay's status → the saved note, its tags and its ruling are unchanged.
45. Retire the clay → in the Retired view it keeps its status and has Edit; change it
    there and save → you stay in the Retired view. The notes search names it with its
    status and "(retired)". Bring it back → the status is kept.
46. In two tabs, open Edit on the same clay. Save in one, then the other → "The settings
    changed while you were working. Here they are now; try again.", with the saved status
    under "Now:".
47. Open the public form and the emails from the steps above → no clay body and no
    status appears.
48. On the phone, open Settings › Clay bodies and a note's tag boxes with a long clay
    name → the Edit button and every label are usable.
49. After the merge: choose Approved or Not approved for each existing clay body (on
    prod, as ceramics staff decide). This is the one step meant for prod.

---

## Automated re-run (optional)

```bash
uv run ruff check . && uv run ruff format --check .
uv run mypy
uv run pytest --cov
```
