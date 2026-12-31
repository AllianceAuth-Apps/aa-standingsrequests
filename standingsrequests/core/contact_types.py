"""Type IDs of contacts."""

from enum import IntEnum


class ContactTypeId(IntEnum):
    """Eve type ID of a contact."""

    CHARACTER_AMARR = 1373
    CHARACTER_KUNNI = 1374
    CHARACTER_CIVRE = 1375
    CHARACTER_DETEIS = 1376
    CHARACTER_GALLENTE = 1377
    CHARACTER_INTAKI = 1378
    CHARACTER_SEBIESTOR = 1379
    CHARACTER_BRUTOR = 1380
    CHARACTER_STATIC = 1381
    CHARACTER_MODIFIER = 1382
    CHARACTER_ACHURA = 1383
    CHARACTER_JIN_MEI = 1384
    CHARACTER_KHANID = 1385
    CHARACTER_VHEROKIOR = 1386
    CHARACTER_DRIFTER = 34574
    CORPORATION = 2

    @property
    def is_character(self) -> bool:
        """Return True if this is the type ID of a character."""
        return self.value in self.character_ids()

    @property
    def is_corporation(self) -> bool:
        """Return True if this is the type ID of a corporation."""
        return self.value in self.corporation_ids()

    @classmethod
    def character_id(cls) -> int:
        """Return the type ID used for new character requests."""
        return cls.CHARACTER_AMARR

    @classmethod
    def character_ids(cls) -> set[int]:
        """Return all type IDs of characters."""
        return {
            cls.CHARACTER_AMARR,
            cls.CHARACTER_KUNNI,
            cls.CHARACTER_CIVRE,
            cls.CHARACTER_DETEIS,
            cls.CHARACTER_GALLENTE,
            cls.CHARACTER_INTAKI,
            cls.CHARACTER_SEBIESTOR,
            cls.CHARACTER_BRUTOR,
            cls.CHARACTER_STATIC,
            cls.CHARACTER_MODIFIER,
            cls.CHARACTER_ACHURA,
            cls.CHARACTER_JIN_MEI,
            cls.CHARACTER_KHANID,
            cls.CHARACTER_VHEROKIOR,
            cls.CHARACTER_DRIFTER,
        }

    @classmethod
    def corporation_ids(cls) -> set[int]:
        """Return all type IDs of corporations."""
        return {cls.CORPORATION}
