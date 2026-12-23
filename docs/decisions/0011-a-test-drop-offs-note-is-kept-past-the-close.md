# 0011: A test drop-off's note is kept past the close, and stays out of emails

Status: proposed. It adds to [0001](0001-the-ceramics-studio-has-its-own-repository.md)'s
rule that the close (#7) deletes personal details, and to
[0007](0007-firing-notes-are-kept-with-their-load-and-are-not-personal-data.md), which
covers only notes that staff write. Planned in
[test-pieces-and-clay-approval](../../.implementation_plans/test-pieces-and-clay-approval/README.md),
for #77 and #78.

The drop-off form will let someone say their drop-off is a test and, if they like, what
they are testing. The form is public and has no sign-in, so that note is free text from
anyone. Staff want to read it next to the firing's result months later. On 23 December
2026 the maintainer chose to keep it for good.

## The note is kept with its drop-off, and checked for personal details

**Chosen:** the close keeps the test tick and the note with the drop-off's ID, pieces and
types, while it deletes the name, email, phone, rejection message and photos. Because it
is kept:

- the form says that staff keep the note, so to leave out names and contact details;
- the server refuses a note over 500 characters, or holding something shaped like an
  email address or a phone number, with the check firing notes use;
- deleting a drop-off made by mistake deletes its note at once;
- staff can change or remove the note at any time, closed drop-offs included (#78), and
  the text they replace is kept nowhere in the record.

**Why:** a test is only useful with its result, which is known after the firing and often
looked up after the drop-off has closed. The note is about glazes and clays, not a
person. Deleting it at the close would lose what the question is for. Copying it into a
firing note would leave two texts to correct, and staff can still write a firing note
with what they learned.

**Consequence, accepted:** the check is by shape, so it can't catch a name. Once the
drop-off closes, a name typed there is a personal detail that nothing deletes until staff
see it and remove it. The table's point-in-time recovery holds replaced or deleted text
for up to 7 days, as it does a closed drop-off's details
([0002](0002-how-the-app-is-built-and-deployed.md)). And three numbers of 3, 3 and 4
digits look like a phone number and are refused; the message says to add units.

**Revisit if:** notes hold personal details in practice, or #12 (keeping a history, then
anonymizing it) is planned: that work must say what happens to these notes.

## The note is shown to staff only

**Chosen:** the note appears only in the staff console. It is in no email, not on the ID
page, and never in a log, an error, an address or a history line. The ID page and the
received email say "Test: Yes".

**Why:** the form sends its received email to whatever address was typed. A free text in
it would let a stranger put their own words in an email from Asmbly's address.

**Consequence, accepted:** the person can't check their note after they submit. Staff
can correct it.

**Revisit if:** the form confirms that the person owns the address.

## What has and has not been seen to work

Nothing is built yet. The shape check itself has been in use for firing notes since
November 2026. The plan's phases say what each test and stage check must show.
