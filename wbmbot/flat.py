import re
import hashlib

class Flat:
    def __init__(self, attributes: dict):
        self.detail_link = attributes.get("detail_url", "")
        self.title = attributes.get("title", "")
        self.total_rent = self._parse_currency(attributes.get("total_rent", 0.0))
        self.base_rent = self._parse_currency(attributes.get("base_rent", 0.0))
        self.size = self._parse_sqm(attributes.get("size", 0.0))
        self.rooms = self._parse_sqm(attributes.get("rooms", 0.0))
        self.zip_code = self._extract_zipcode(attributes.get("zip_code", ""))
        self.property_attrs = [attr.lower() for attr in attributes.get("property_attrs", [])]
        # WBM sometimes puts WBS only in the title (e.g. "mit WBS 140"), not the feature list.
        self._card_wbs = any(self._mentions_wbs(attr) for attr in self.property_attrs)
        self.wbs = self._card_wbs or self._title_mentions_wbs(self.title)
        self.available = attributes.get("available", True)
        self.floor = self.parse_floor(attributes.get("floor"))
        self.floor_label = str(attributes.get("floor") or "").strip()
        # Compute hash for deduplication
        self.hash = self._compute_hash()

    # Skip reasons, as shown in run logs and the weekly summary. They name the rule, never
    # the user's own limits, because Actions logs of public repositories are public.
    REASONS = {
        "rent": "total rent above maximum",
        "rooms_min": "fewer rooms than minimum",
        "rooms_max": "more rooms than maximum",
        "size": "smaller than minimum size",
        "wbs": "WBS requirement does not match",
        "keywords": "missing required features",
        "location": "outside the zip-code areas",
        "floor_min": "below minimum floor",
        "floor_max": "above maximum floor",
        "income_ratio": "base rent outside WBM's income ratio",
        "unavailable": "no longer available",
        "already_applied": "already applied",
    }

    def mismatch_reason(self, user):
        """First search criterion this flat fails, or None. Floor is only known after update_details."""
        if self.total_rent > user.max_rent:
            return "rent"
        if self.rooms < user.min_rooms:
            return "rooms_min"
        if user.max_rooms is not None and self.rooms > user.max_rooms:
            return "rooms_max"
        if self.size < user.min_sqm:
            return "size"
        if user.wbs != self.wbs:
            return "wbs"
        if user.kw_filter and not all(
                keyword in " ".join(self.property_attrs).lower() for keyword in user.kw_filter):
            return "keywords"
        if user.loc_filter and not any(
                self.zip_code.startswith(prefix.strip()) for prefix in user.loc_filter if prefix.strip()):
            return "location"
        return self._floor_reason(user)

    def matches_criteria(self, user):
        return self.mismatch_reason(user) is None

    def _floor_reason(self, user):
        # Unknown floor (no detail page yet, or unreadable) never excludes a flat.
        if self.floor is None:
            return None
        min_floor = getattr(user, "min_floor", None)
        max_floor = getattr(user, "max_floor", None)
        if self.floor == self.TOP_FLOOR:
            # Dachgeschoss is the building's top floor: it satisfies any minimum but
            # its number is unknown, so it fails an explicit maximum.
            return "floor_max" if max_floor is not None else None
        if min_floor is not None and self.floor < min_floor:
            return "floor_min"
        if max_floor is not None and self.floor > max_floor:
            return "floor_max"
        return None

    def within_range(self, user):
        # base_rent may be None when detail scrape/parse fails
        if self.base_rent is None or user.net_income is None:
            return False
        if not (0.15 * user.net_income <= self.base_rent <= 0.30 * user.net_income):
            return False
        return True

    TOP_FLOOR = float("inf")

    @classmethod
    def parse_floor(cls, value):
        """WBM 'Etage' value -> floor number: EG=0, UG/Souterrain=-1, DG=TOP_FLOOR, '3'/'3. OG'=3."""
        if value is None:
            return None
        text = str(value).strip().lower()
        if not text:
            return None
        if re.search(r"\bdg\b|dachgeschoss|penthouse", text):
            return cls.TOP_FLOOR
        if re.search(r"\b(?:eg|hp)\b|erdgeschoss|hochparterre|parterre", text):
            return 0.0
        if re.search(r"\b(?:ug|sout\.?)\b|souterrain|untergeschoss|keller", text):
            return -1.0
        match = re.search(r"-?\d+", text)
        return float(match.group()) if match else None

    def update_details(self, detail_attrs: dict):
        # Update or add attributes only available from detail page
        if not detail_attrs:
            return
        if "available" in detail_attrs:
            self.available = bool(detail_attrs["available"])
        if "base_rent" in detail_attrs:
            self.base_rent = self._parse_currency(detail_attrs.get("base_rent", ""))
        if "detail_url" in detail_attrs:
            self.detail_link = detail_attrs.get("detail_url", "")
        # Detail page "WBS erforderlich: Ja/Nein" is authoritative; never downgrade a WBS signal.
        if detail_attrs.get("wbs_required") is not None:
            self.wbs = self.wbs or bool(detail_attrs["wbs_required"])
        if self._description_mentions_wbs(detail_attrs.get("description")):
            self.wbs = True
        if detail_attrs.get("floor"):
            self.floor = self.parse_floor(detail_attrs["floor"])
            self.floor_label = str(detail_attrs["floor"]).strip()
        # can be extended to retrieve more attributes from details page

    def _compute_hash(self):
        # Uses the card feature-list signal only, so hashes of already-applied flats stay stable.
        hash_input = f"{self.title}{self.total_rent}{self.size}{self.rooms}{self.zip_code}{self._card_wbs}"
        return hashlib.sha256(hash_input.encode('utf-8')).hexdigest()

    @staticmethod
    def _mentions_wbs(text):
        return bool(re.search(r"(?i)\bwbs\b|wohnberechtigungsschein", text or ""))

    @staticmethod
    def _title_mentions_wbs(text):
        # Any "WBS" in the title marks the flat as WBS-only, however it is written
        # ("WBS140", "WBS_160", "mitWBS", "Wohnberechtigung"). Not used for the hash.
        return bool(re.search(r"(?i)wbs|wohnberechtigung", text or ""))

    _NO_WBS_RE = re.compile(
        r"(?i)\b(?:kein(?:en|e)?|ohne)\s+(?:wbs|wohnberechtigungsschein)\b"
        r"|\b(?:wbs|wohnberechtigungsschein)\s+(?:ist\s+)?nicht\s+(?:erforderlich|notwendig|n[öo]tig)"
    )

    @classmethod
    def _description_mentions_wbs(cls, text):
        # Any WBS mention in the description counts, except explicit "kein/ohne WBS" phrases.
        if not isinstance(text, str):
            return False
        return cls._title_mentions_wbs(cls._NO_WBS_RE.sub(" ", text))

    @staticmethod
    def _parse_currency(value):
        if value is None or value == "":
            return None
        if isinstance(value, (int, float)):
            return float(value)
        try:
            cleaned = re.sub(r"\s+", "", str(value))
            cleaned = re.sub(r"(?i)[€]|eur", "", cleaned)
            if "," in cleaned and "." in cleaned:
                if cleaned.rfind(",") > cleaned.rfind("."):
                    cleaned = cleaned.replace(".", "").replace(",", ".")
                else:
                    cleaned = cleaned.replace(",", "")
            elif "," in cleaned:
                cleaned = cleaned.replace(",", ".")
            return float(cleaned)
        except (ValueError, AttributeError):
            return None

    @staticmethod
    def _parse_sqm(value):
        if value is None or value == "":
            return None
        if isinstance(value, (int, float)):
            return float(value)
        try:
            cleaned = re.sub(r"\s+", "", str(value))
            cleaned = re.sub(r"(?i)m[²2]|sqm", "", cleaned)
            if "," in cleaned and "." in cleaned:
                if cleaned.rfind(",") > cleaned.rfind("."):
                    cleaned = cleaned.replace(".", "").replace(",", ".")
                else:
                    cleaned = cleaned.replace(",", "")
            elif "," in cleaned:
                cleaned = cleaned.replace(",", ".")
            return float(cleaned)
        except (ValueError, AttributeError):
            return None

    @staticmethod
    def _extract_zipcode(text):
        match = re.search(r'\b\d{5}\b', text)
        return match.group() if match else ""