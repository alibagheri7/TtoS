from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class PartSelection:
    """Represents the page selection for a single part."""

    raw_text: str = ""
    pages: set[int] = field(default_factory=set)


class PageSelectionManager:
    """Manages page selection state and logic for all parts."""

    def __init__(self) -> None:
        self._parts: dict[int, PartSelection] = {1: PartSelection()}
        self._current_part: int = 1
        self._total_pages: int = 0

    def set_total_pages(self, total: int) -> None:
        """Sets the total number of pages in the document."""
        self._total_pages = total

    def switch_part(self, new_part_num: int) -> None:
        """Switches the currently active part."""
        if new_part_num not in self._parts:
            self._parts[new_part_num] = PartSelection()
        self._current_part = new_part_num

    def add_part(self) -> int:
        """Adds a new part and switches to it."""
        # First, ensure the current part exists
        if self._current_part not in self._parts:
            self._parts[self._current_part] = PartSelection()

        new_num = max(self._parts.keys(), default=0) + 1
        self._parts[new_num] = PartSelection()
        self.switch_part(new_num)
        return new_num

    def remove_part(self) -> int:
        """Removes the current part and switches to a valid one."""
        if len(self._parts) <= 1:
            return self._current_part

        cur = self._current_part
        if cur in self._parts:
            del self._parts[cur]

        # Re-number the parts to be consecutive
        ordered = sorted(self._parts.items(), key=lambda kv: kv[0])
        self._parts = {i + 1: sel for i, (_old, sel) in enumerate(ordered)}

        new_index = min(cur - 1, len(self._parts) - 1)
        new_part_num = new_index + 1
        self.switch_part(new_part_num)
        return new_part_num

    def get_current_pages(self) -> set[int]:
        """Gets the page set for the currently active part."""
        sel = self._parts.get(self._current_part)
        return sel.pages if sel else set()

    def get_current_raw_text(self) -> str:
        """Gets the raw text for the currently active part."""
        sel = self._parts.get(self._current_part)
        return sel.raw_text if sel else ""

    def update_selection_from_text(self, part_num: int, text: str) -> None:
        """Updates a part's selection based on new text."""
        sel = self._parts.get(part_num)
        if not sel:
            sel = PartSelection()
            self._parts[part_num] = sel

        sel.raw_text = text.strip()
        sel.pages = self._parse_ranges_text(text)

    def toggle_page(self, page_num: int) -> str:
        """Toggles a single page in the current part's selection."""
        current_pages = self.get_current_pages()
        if page_num in current_pages:
            current_pages.remove(page_num)
        else:
            current_pages.add(page_num)

        new_text = self.pages_to_text(current_pages)
        self.update_selection_from_text(self._current_part, new_text)
        return new_text

    def select_all(self) -> str:
        """Selects all pages and returns the corresponding text."""
        if self._total_pages == 0:
            return ""
        all_pages = set(range(1, self._total_pages + 1))
        new_text = self.pages_to_text(all_pages)
        self.update_selection_from_text(self._current_part, new_text)
        return new_text

    def clear_all(self) -> str:
        """Clears the current part's selection."""
        self.update_selection_from_text(self._current_part, "")
        return ""

    def _page_range(self, start: int, end: int) -> range:
        """Intersect with the document before expanding either direction of a range."""
        if start > end:
            start, end = end, start
        if self._total_pages > 0:
            end = min(end, self._total_pages)
        return range(max(1, start), end + 1)

    def add_range(self, start: int, end: int) -> str:
        """Adds a range of pages to the current part's selection."""
        current_pages = self.get_current_pages()
        current_pages.update(self._page_range(start, end))

        new_text = self.pages_to_text(current_pages)
        self.update_selection_from_text(self._current_part, new_text)
        return new_text

    def get_all_parts_for_persistence(self) -> list[dict]:
        """Serializes all parts for saving to settings."""
        parts_serial = []
        for idx in sorted(self._parts.keys()):
            sel = self._parts.get(idx) or PartSelection()
            parts_serial.append(
                {
                    "raw_text": sel.raw_text or "",
                    "pages": sorted(list(sel.pages or set())),
                }
            )
        return parts_serial

    def load_parts_from_persistence(self, parts_data: list[dict]) -> None:
        """Loads all parts from a settings structure."""
        if not parts_data:
            self._parts = {1: PartSelection()}
            self._current_part = 1
            return

        new_parts: dict[int, PartSelection] = {}
        for i, entry in enumerate(parts_data, start=1):
            raw = str((entry or {}).get("raw_text", "") or "")
            pages_list = (entry or {}).get("pages") or []
            pages = {p for p in pages_list if isinstance(p, int) and 1 <= p <= self._total_pages}
            # A partial or damaged saved entry must not display a different range
            # from the one used for export.
            if self._total_pages and self._parse_ranges_text(raw) != pages:
                if pages:
                    raw = self.pages_to_text(pages)
                else:
                    pages = self._parse_ranges_text(raw)
            new_parts[i] = PartSelection(raw_text=raw, pages=pages)

        self._parts = new_parts if new_parts else {1: PartSelection()}
        self._current_part = 1

    def _parse_ranges_text(self, text: str) -> set[int]:
        """Parses page ranges (e.g., "1-3,5") into a set of 1-indexed pages.

        Behavior:
        - When total pages are known (> 0): drop any pages outside 1..total (no clamping).
        - When total pages are unknown (0): accept pages >= 1; negatives and 0 are ignored.
        - Ranges with reversed endpoints (e.g., "5-2") are normalized to ascending.
        - Invalid tokens are ignored.
        """
        new_set: set[int] = set()
        txt = (text or "").strip()
        if not txt:
            return new_set
        parts = [p.strip() for p in txt.split(",") if p.strip()]
        for part in parts:
            start, separator, end = part.partition("-")
            try:
                first = int(start)
                last = int(end) if separator else first
            except ValueError:
                continue
            new_set.update(self._page_range(first, last))
        return new_set

    @staticmethod
    def pages_to_text(pages: set[int]) -> str:
        """Converts a set of page numbers to a compact string (e.g., '1-3,5')."""
        if not pages:
            return ""
        nums = sorted(list(pages))
        segments: list[str] = []
        start = prev = nums[0]
        for n in nums[1:]:
            if n == prev + 1:
                prev = n
                continue
            segments.append(f"{start}-{prev}" if start != prev else f"{start}")
            start = prev = n
        segments.append(f"{start}-{prev}" if start != prev else f"{start}")
        return ",".join(segments)

    def get_parts(self) -> dict[int, PartSelection]:
        """Returns the internal parts dictionary."""
        return self._parts

    def get_current_part_num(self) -> int:
        """Returns the current part number."""
        return self._current_part
