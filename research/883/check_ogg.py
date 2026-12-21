"""Report page continuity for one local Ogg export without decoding its audio."""
from argparse import ArgumentParser
from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import struct

HEADER = struct.Struct("<4sBBqIIIB")
BOS = 0x02
EOS = 0x04
SEQ_MODULUS = 1 << 32


@dataclass
class LogicalStream:
    begins: bool
    first: int
    ends: bool = False
    last: int | None = None
    seen: set[int] = field(default_factory=set)
    repeated: int = 0
    out_of_order: int = 0
    pages_after_end: int = 0
    unexpected_bos: int = 0

    def add(self, sequence, flags):
        if self.last is not None:
            # Unwrap a 32-bit sequence number relative to the highest observed page.
            delta = (sequence - self.last + SEQ_MODULUS // 2) % SEQ_MODULUS - SEQ_MODULUS // 2
            sequence = self.last + delta
            if self.ends:
                self.pages_after_end += 1
            if flags & BOS:
                self.unexpected_bos += 1
        if sequence in self.seen:
            self.repeated += 1
            return
        self.seen.add(sequence)
        if self.last is not None and sequence < self.last:
            self.out_of_order += 1
            return
        self.last = sequence
        self.ends = bool(flags & EOS)

    def report(self):
        return {
            "beginning_flag": self.begins,
            "first_sequence_zero": self.first == 0,
            "ending_flag": self.ends,
            "missing_sequence_numbers": self.last - min(self.seen) + 1 - len(self.seen),
            "repeated_pages": self.repeated,
            "out_of_order_pages": self.out_of_order,
            "pages_after_end": self.pages_after_end,
            "unexpected_beginning_flags": self.unexpected_bos,
        }


def inspect(path):
    active = {}
    streams = []
    page_count = 0
    reused_serials = 0
    framing = "ok"
    with path.open("rb") as source:
        start = os.fstat(source.fileno())
        while header := source.read(HEADER.size):
            if len(header) != HEADER.size:
                framing = "truncated_header"
                break
            capture, version, flags, _, serial, sequence, _, segment_count = HEADER.unpack(header)
            if capture != b"OggS" or version != 0:
                framing = "invalid_header"
                break
            table = source.read(segment_count)
            if len(table) != segment_count:
                framing = "truncated_segment_table"
                break
            payload_size = sum(table)
            if len(source.read(payload_size)) != payload_size:
                framing = "truncated_payload"
                break
            stream = active.get(serial)
            if stream is None or (stream.ends and flags & BOS and sequence == 0):
                reused_serials += stream is not None
                stream = LogicalStream(bool(flags & BOS), sequence)
                active[serial] = stream
                streams.append(stream)
            stream.add(sequence, flags)
            page_count += 1
        end = path.stat()
        if (start.st_ino, start.st_size, start.st_mtime_ns) != (end.st_ino, end.st_size, end.st_mtime_ns):
            raise ValueError("File changed during inspection")

    reports = [stream.report() for stream in streams]
    return {
        "framing": framing if page_count or framing != "ok" else "empty",
        "pages": page_count,
        "reused_serials": reused_serials,
        "streams": reports,
    }


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    args = parser.parse_args()
    try:
        result = inspect(args.file)
    except (OSError, ValueError):
        parser.exit(1, "Soubor nelze zkontrolovat nebo se během kontroly změnil.\n")
    print(json.dumps(result, indent=2))
    clean = result["framing"] == "ok" and not result["reused_serials"] and all(
        stream["beginning_flag"] and stream["first_sequence_zero"] and stream["ending_flag"]
        and not any(stream[key] for key in (
            "missing_sequence_numbers", "repeated_pages", "out_of_order_pages",
            "pages_after_end", "unexpected_beginning_flags"
        ))
        for stream in result["streams"]
    )
    return 0 if clean else 2


if __name__ == "__main__":
    raise SystemExit(main())
