"""Staff correcting a drop-off's test tick and note, in any state but deleted (#78).

One change to one record: no email is queued, read or changed, no load is touched, and no
history line is written. The note is a person's words: it never appears in a `repr`, an
error or a log. Logs carry the drop-off's ID, the staff username and the tick only.
"""

from dataclasses import dataclass, field

from asmbly_ceramics.domain.dropoff import change_test
from asmbly_ceramics.domain.errors import NotFound
from asmbly_ceramics.domain.ids import DropOffId
from asmbly_ceramics.ports.clock import Clock
from asmbly_ceramics.ports.records import Conflict, Records, Update
from asmbly_ceramics.ports.staff import StaffMember
from asmbly_ceramics.use_cases.log import log_event


@dataclass(frozen=True, slots=True)
class CorrectRequest:
    drop_off_id: DropOffId
    test: bool
    test_note: str = field(repr=False)
    version: int  # the version the staff member saw
    staff: StaffMember


class CorrectDropOff:
    def __init__(self, records: Records, clock: Clock) -> None:
        self._records = records
        self._clock = clock

    def __call__(self, request: CorrectRequest) -> None:
        """Stores the tick and the note; nothing is stored or logged when neither changes.
        `NotFound`, `Conflict` (someone else changed the drop-off since),
        `DropOffNotEditable` (deleted), `InvalidDetails` (the note)."""
        drop_off = self._records.drop_off(request.drop_off_id)
        if drop_off is None:
            raise NotFound(request.drop_off_id)
        if drop_off.version != request.version:
            raise Conflict([str(drop_off.id)])
        changed = change_test(
            drop_off,
            test=request.test,
            note=request.test_note,
            by=request.staff.username,
            at=self._clock.now(),
        )
        if changed is drop_off:
            return
        self._records.commit([Update(changed)])
        log_event(
            "drop_off_corrected",
            drop_off_id=str(changed.id),
            user=request.staff.username,
            outcome="test" if changed.test else "not_test",
        )
