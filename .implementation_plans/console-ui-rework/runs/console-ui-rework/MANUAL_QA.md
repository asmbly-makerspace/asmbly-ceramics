# Manual QA: Console UI rework

Manual acceptance steps for `feat/console-ui-rework`, organized by story so each check
maps back to an issue (#4, #42, #6, #47, #69).

> **Automated coverage** already passed the integration gate: 4231 tests passed and
> coverage 99.40% (the floor is in `pyproject.toml`). `sam validate` was skipped: this
> branch changes nothing under `infra/`. Three `[awk]` cases in
> `tests/repo/test_offshore_guardrails.py` failed in the build container only; CI's
> `PR check` on pull request #71 passes them. The domain's rules are tested against the
> in-memory fakes. The steps below cover what a person should confirm in the console
> after the merge, on stage and prod.

## Read this first: these checks can only run after the merge

The console can't be run locally: `web/local.py` serves only the public drop-off form.
So every step below runs on **stage** (`ceramics-stage.asmbly.org`), and stage has this
branch only after it is merged. A merge to `main` deploys stage, runs
`scripts/smoke.py`, then deploys prod straight after, with no pause between them.

The phases name several stage checks: the colours (phase 2); the load page's steps,
timeline and tray at phone and desktop widths (phases 3 and 4); the settings sections
(phase 5); kiln counts, new elements and default programs (phase 6). None of them can be
done before the merge. **The maintainer decided (2026-12-12):** merge, then do them on
stage and prod after the merge. The rollback is a revert pull request (see [the
operations runbook](../../../../docs/runbooks/operations.md)).

## Prerequisites

- Where: **stage**, after the merge's stage deploy. Nothing runs locally. Admin action at
  merge, by the maintainer (not a step below): edit story #4's criterion "once *firing*,
  nothing can be added or removed" to "once *firing*, nothing can be removed, and a
  drop-off is added only after staff confirm it", and add a Decided line to epic #1
  (2026-12-11: a firing load takes a missed drop-off, one at a time and after a confirm;
  removing stays loading-only). Step 14 refers to it.
- Accounts: a staff account in the `ceramics` group, and one signed in to Asmbly's staff
  sign-in but outside that group (to see "not allowed"). The public form needs no account.
- Data: in the console, make a test kiln if none is spare (Settings, Kilns, "Add kiln")
  and use any firing types. Make three waiting drop-offs on the public form at
  `ceramics-stage.asmbly.org`, each with a name like "Test Potter", an address at
  `example.org` (or your own inbox, to see the emails), and a photo you took for the
  purpose. Two should be of the firing type you will use for the test load (call them
  AC-a and AC-b), one of another type (AC-c). Start one load as a **test firing** (the
  option beside kiln, firing type and date) so the steps do not touch real kilns' counts.
- Made-up details only, never a member's, never a real photo.
- Devices: a phone and a desktop browser. Steps marked "phone" and "desktop" are repeated
  at each width.

---

## #4: Build a kiln load and fire it (phases 1, 3, 4)

1. Stage, desktop, signed in as staff: open Loads, start a test load (kiln, firing type,
   today's date, test firing ticked). → its page opens with the status steps "1 Loading"
   (current, pink), "2 Start firing" and "3 Fired"; a "Waiting · not in a load yet" tray
   sits beside the load (side by side), with the load card's top edge pink.
2. Phone width (or a narrow window): reload the same page. → the load comes first and the
   tray is stacked under it; the page does not scroll sideways.
3. Before adding anything on a non-test load: start a second, non-test load and look at
   "2 Start firing". → it is disabled, with the hint "Add a drop-off first."
4. On the test load, tick AC-a and AC-b in the tray and press "Add selected". → both move
   into "In L-n"; the totals update.
5. In the tray, choose "All firing types" (the tray lists only the load's firing type
   until then), then press "Add" next to AC-c, a different firing type. → "AC-c is
   <its type>. This load is <the load's>." asks to confirm the mismatch; "Add anyway"
   adds it, and "Don't add" leaves it waiting. Remove it
   again from the load's row (Remove), then choose "All firing types" again → it is back
   in the tray.
6. Press "2 Start firing ›". → the load is firing; step 1 shows a tick; "3 Mark fired ›"
   is now the button, with the hint "Heads up: this emails 2 people “Ready for pickup”.
   You'll be asked to confirm first." Nothing is emailed yet.
7. The tray is now one line: "N <firing type> drop-offs are still waiting." with "Show
   waiting list". Press it. → the tray opens; each row has "Add to L-n…" (no tick boxes),
   and a "Hide waiting list" link appears.
8. In the opened tray, choose "All firing types" (AC-c is another firing type, so it
   isn't listed until then). Press "Add to L-n…" on AC-c's row, then "Don't add". →
   nothing changes. Press it again. → a question first reads "Add AC-c to L-n?" with the
   line that AC-c gets the “Ready for pickup” email with the rest; the status step
   "3 Mark fired" shows as dashed text while the question is open. Press "Yes, add AC-c".
   → since AC-c's firing type differs from the load's, a second question follows: "AC-c is
   <its type>. This load is <the load's>." Press "Add anyway". → AC-c is in the load, the
   tray stays open, and the load's history has a line "Added AC-c while firing". (A
   drop-off of the load's own firing type is added by "Yes" alone.)
9. Refusal: on the firing load, look at "In L-n" and the opened tray. → no Remove
   button on any row (removing stays loading-only) and no "Add selected" or tick boxes
   (adding several at once stays loading-only).
10. Press "3 Mark fired ›". → "Mark fired?" asks first, with "Yes, mark fired and send 3
    emails"; the step shows as dashed text. Confirm. → the load is fired; the emails list
    shows one "Ready for pickup" email for each of AC-a, AC-b and AC-c (including the one
    added while firing), from the studio's address at `asmbly.org`, with the drop-off's ID
    and photos. In your own inbox, the email for each arrives.
11. Marking it fired again, or reloading and pressing nothing, sends nothing more (the
    "3 Fired" step has no button).
12. On the fired load: the tray is one line with "Show waiting list" and "Start the next
    <firing type> load". Open the list. → it is view only (no Add buttons). Follow "Start
    the next … load". → Loads opens with that kiln and firing type chosen.
13. Delete a spare load: "Delete load" asks "Delete load L-n?" and a typed ID before it
    deletes. → the load is gone and the list says so.
14. After the maintainer's admin action at merge (editing #4's criterion and adding the
    epic's Decided line): read story #4's text. → the "firing" criterion matches steps 8
    and 9 (a confirm to add, nothing can be removed). Until it is edited, the issue still
    says nothing can be added once firing.
15. Signed in but outside the `ceramics` group, open a load's page on stage. → "not
    allowed"; nothing of the load is shown.

## #42: Firing record and steps (phase 3)

16. On a load page, desktop: find the Timeline card under the steps. → one line per step
    reached: label, who ("staff username" or "not recorded") and the date and time, each
    with an "Edit" link when it can be corrected.
17. Press the Timeline's Edit for the Fired step (or Started). → that line becomes a
    panel with "Save time" (a time box, Austin time) and "Save who" (the staff to pick
    from); the address now has `?edit=step-…` and the time box has the focus. Fired's hint
    reads "Changes the load's time only. Its drop-offs keep theirs." Press Cancel. → the
    plain line returns and the focus goes back to the page.
18. Edit the started step, change the time, press "Save time". → the line shows the new
    time and the load's history keeps the old time and who changed it. Try an empty or
    clearly impossible time → a message by the field, and nothing saved.
19. Edit "who" for a step, pick another username, press "Save who". → the line shows the
    new username with the same time; the history shows the old and the new username.
20. On the load, press "Edit firing record" (`?edit=record`). → the record becomes a form
    with one-tap choices for cone and speed (each with "—" for not recorded) and number
    boxes with their units joined to them (hours, minutes, %, °F, $). Enter a % full of
    150 and save. → refused, with a message naming the field and the range; what you
    typed stays. Correct it to 80, add a cone, speed and hold, and save. → the readout
    shows the values as plain text; no email is sent and the load's drop-offs are
    unchanged; the history has a line for the change.
21. A test firing, started with no drop-offs: press "2 Start firing ›", then "3 Mark
    fired ›", confirming "Yes, mark fired". → it works with no drop-offs and sends no
    email. A non-test load with no drop-offs cannot start firing (step 3).
22. On the load, "Add a note" (`?edit=note`) opens a text box with the focus; save a note
    like "Test note, door closed late". → it appears under the notes as text. Try a note
    holding something shaped like an email address → refused with a message; nothing is
    saved. (Use no real address.)
23. Keyboard: from the top of the load page press Tab. → it reaches the "2 Start firing"
    (or "3 Mark fired") button before the rest of the page; Edit then Cancel returns the
    focus to the page.
24. Known trade-off, to see once: type something in the open firing record or Add a note
    box, tick two boxes in the waiting list while loading, then follow any Edit link
    (for example a Timeline Edit). → the page reloads; the typed text and the ticks are
    lost. This is expected (the Edit links reload the page; there is no JavaScript).
25. Phone and desktop screenshots, as phases 3 and 4 name, after the merge: the load
    loading, firing and fired, and each `?edit=` view (details, each step, record, note).
    → nothing is cut off, no page scrolls sideways at about 390 px width, and every
    message sits by its field.

## #6: Settings (phases 5, 6)

26. Desktop: open Settings from the console's tabs. → it opens on Kilns at
    `/console/settings/kilns`, with a section nav down the left under two headings:
    "Studio lists" (Kilns, Firing types, Glaze types, Rejection reasons, Cones, Clay
    bodies) and "Studio" (Emails and pickup, Change history); the current section is
    marked. Open each of the eight; each has its own address `/console/settings/<section>`
    (`firing-types`, `glaze-types`, `reasons`, `cones`, `clay-bodies`, `emails`,
    `history`). On a phone, the nav stacks above the section; no sideways scroll.
27. Glaze types: press "Add glaze type". → a panel opens with the name field; "Cancel"
    closes it. Add one named "Test Glaze 1". → it is in the Active table; the "Active · n"
    count goes up and a notice says it was added.
28. "Retire" it. → it leaves Active and shows under "Retired · n". Open the Retired view
    and press "Bring back" → it is Active again. Retire it once more and press "Delete"
    (offered only for an item nothing uses) → it is gone for good. An item in use shows
    no Delete.
29. Emails and pickup (`/console/settings/emails`): change the pickup window by one day
    and save: first save with no change. → it saves
    and shows a notice; nothing else changes. Then
    enter a sending address that is not at `asmbly.org`. → refused with a message and
    the old address stays.
30. Press "Send a test email to me" with a valid `asmbly.org` sending address you may
    use. → "A test email is on its way to you from the new address." arrives in the
    inbox of your staff account, from that address, before anything is saved. (If you
    don't want to change the address, test with the current one.)
31. Press Enter in the sending field. → it saves the settings; it does not send the test
    email.
32. Change history (`/console/settings/history`): the changes above are listed with the
    username and time. If there are many, "Older changes" pages back; reload shows the
    same page.
33. A signed-in account outside the `ceramics` group opens `/console/settings/kilns`. →
    "not allowed". A signed-out browser opens the same address → it goes to the staff
    sign-in and, once signed in, back to the page. An unknown section's address shows
    "No such settings section."
34. Kilns (`/console/settings/kilns`): the table has "Since new elements" and "All time"
    columns for each kiln. On the test kiln press "Edit". → its row swaps for forms: the
    line "Now: not set" (or the current counts with their day), the two number fields
    "Firings since new elements" and "All time" (blank to start), "Save counts",
    "New elements fitted…", Retire and Cancel. Enter 12 and 340, press "Save counts". →
    the columns show 12 and 340 with "Set <today's date>" under the first.
35. Enter a negative count or a letter and save. → refused with a message by the field
    ("Check the firing counts…"); nothing is saved.
36. Press "New elements fitted…". → the page asks first (`?confirm=elements`); press
    Cancel → nothing changes. Press it again and "Yes, new elements". → the "Since new
    elements" count restarts at 0 and the all-time count stays; the history records
    it with your username.
37. Retire the test kiln and bring it back. → it moves between Active and Retired as in
    step 28.

## #47: A firing type's default program on the firing record's controls (phase 6)

38. Firing types (`/console/settings/firing-types`): the table has a "Default program"
    column showing "None" in muted text, or a summary. Press "Edit" on one. → its row
    swaps for a "Default program" group with one-tap choices for cone and speed (each
    with "—", "not set"), and number boxes with joined units for preheat and hold; these
    look the same as the firing record's controls on a load (step 20).
39. Choose a cone and a speed, enter preheat and hold, press "Save program". → the row
    shows the summary. Enter an out-of-range hold and save. → refused with "Check the
    default program: the fields marked need fixing." and a message on the field; the
    typed values stay; the message's "Go to <firing type>" link lands on that firing
    type's row (`#item-<id>`).
40. Edit again, press "—" on every choice and clear the boxes, "Save program". → the
    column shows "None".

## #69: Console UI rework, tracking issue (phases 2, 3, 4, 5, 6)

41. Desktop and phone, any console page: look at the colours. → buttons, quiet buttons,
    links and the next status step ("2 Start firing ›", "3 Mark fired ›") are Asmbly
    purple; current and done steps, IDs, the active tab's underline, the selection chips
    ("Active · n", the tray's filter) and edit panels are ceramics pink; only Delete
    (and "Delete load") is red. The Sign out button in the band is readable. `/`, the
    public form, looks as it did.
42. Hover or focus a primary button. → it changes to the darker hover purple, a focus
    ring is visible, and text stays readable.
43. Look through the load page, the firing record, the notes and Settings for any
    drop-down card ("Firing counts: not set", "New elements…", "Correct time", "Change
    who", "Edit firing record", "Add a note"). → none: each is plain text with an Edit
    link, a button or a form in the page.
44. Look at the Waiting tab and the Loads list. → they look as before, in the new colours;
    nothing is missing.
45. After the merge's deploy, both smoke tests pass: Deploy's stage run and its prod run
    of `scripts/smoke.py` (including `console-pages`). → both green in the Actions tab.
    Admin actions that remain after prod (the maintainer's, not steps): tell ceramics staff
    about the new load page and settings (where Correct time and Change who went, and the
    settings sections), and note the design system's StatusSteps card that the next step
    may be the action.

---

## Automated re-run (optional)

```bash
uv run ruff check . && uv run ruff format --check .
uv run mypy
uv run pytest --cov
```
