"""The religious calendars of the holiday catalogue, built from the holidays library's own calendar rules.

What: one small holidays-library entity per religion (Christian, Catholic, Orthodox, Jewish, Islamic, Hindu, Sikh,
Jain, Buddhist and the Chinese lunar calendar), each adding that religion's well-known days under plain English names.
Why: the library files religious days under countries ("Eid al-Fitr Holiday" in Saudi Arabia, Hanukkah in Israel);
a photographer looks for "Hanukkah" or "Diwali" wherever the photos were taken (Spec 3, Holiday calendar).
Outcome: FAITHS, religion name -> entity class; each class is used like a country of the library, and its dates come
from the library's lunar and lunisolar tables (Hebrew, Islamic, Hindu, Chinese, Buddhist) and Easter rules. The tables
cover limited years (Hebrew from 1947, Islamic from 1924, most Hindu, Sikh and Jain days 2001 to 2035); outside them a
holiday simply has no date that year.
"""
from __future__ import annotations

from typing import Any

from holidays import HolidayBase
from holidays.calendars.julian import JULIAN_CALENDAR
from holidays.groups import (BuddhistCalendarHolidays, ChineseCalendarHolidays, ChristianHolidays,
                             HebrewCalendarHolidays, HinduCalendarHolidays, IslamicHolidays)


class Christian(HolidayBase, ChristianHolidays):
    start_year, end_year = 1800, 2200            # Easter and fixed days work for any year

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        ChristianHolidays.__init__(self)
        super().__init__(*args, **kwargs)

    def _populate_public_holidays(self) -> None:
        self._add_epiphany_day("Epiphany")
        self._add_carnival_tuesday("Carnival")
        self._add_ash_wednesday("Ash Wednesday")
        self._add_palm_sunday("Palm Sunday")
        self._add_holy_thursday("Maundy Thursday")
        self._add_good_friday("Good Friday")
        self._add_holy_saturday("Holy Saturday")
        self._add_easter_sunday("Easter")
        self._add_easter_monday("Easter Monday")
        self._add_ascension_thursday("Ascension Day")
        self._add_pentecost("Pentecost")
        self._add_pentecost_monday("Whit Monday")
        self._add_trinity_sunday("Trinity Sunday")
        self._add_christmas_eve("Christmas Eve")
        self._add_christmas_day("Christmas")
        self._add_christmas_day_two("Saint Stephen's Day")


class Catholic(HolidayBase, ChristianHolidays):
    start_year, end_year = 1800, 2200            # Easter and fixed days work for any year

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        ChristianHolidays.__init__(self)
        super().__init__(*args, **kwargs)

    def _populate_public_holidays(self) -> None:
        self._add_saint_josephs_day("Saint Joseph's Day")
        self._add_corpus_christi_day("Corpus Christi")
        self._add_saints_peter_and_paul_day("Saints Peter and Paul")
        self._add_assumption_of_mary_day("Assumption of Mary")
        self._add_all_saints_day("All Saints' Day")
        self._add_all_souls_day("All Souls' Day")
        self._add_immaculate_conception_day("Immaculate Conception")


class Orthodox(HolidayBase, ChristianHolidays):
    start_year, end_year = 1800, 2200            # Easter and fixed days work for any year

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        ChristianHolidays.__init__(self, JULIAN_CALENDAR)
        super().__init__(*args, **kwargs)

    def _populate_public_holidays(self) -> None:
        self._add_christmas_day("Orthodox Christmas")
        self._add_epiphany_day("Theophany")
        self._add_good_friday("Orthodox Good Friday")
        self._add_easter_sunday("Orthodox Easter")
        self._add_easter_monday("Orthodox Easter Monday")
        self._add_ascension_thursday("Orthodox Ascension Day")
        self._add_pentecost("Orthodox Pentecost")


class Jewish(HolidayBase, HebrewCalendarHolidays):
    start_year = 1947                            # the library's Hebrew calendar table starts here

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        HebrewCalendarHolidays.__init__(self)
        super().__init__(*args, **kwargs)

    def _populate_public_holidays(self) -> None:
        self._add_purim("Purim")
        self._add_passover("Passover")
        self._add_lag_baomer("Lag BaOmer")
        self._add_shavuot("Shavuot")
        self._add_rosh_hashanah("Rosh Hashanah")
        self._add_yom_kippur("Yom Kippur")
        self._add_sukkot("Sukkot")
        self._add_sukkot("Simchat Torah", 8)
        self._add_hanukkah("Hanukkah")


class Islamic(HolidayBase, IslamicHolidays):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        IslamicHolidays.__init__(self, show_estimated=False)
        super().__init__(*args, **kwargs)

    def _populate_public_holidays(self) -> None:
        self._add_islamic_new_year_day("Islamic New Year")
        self._add_ashura_day("Ashura")
        self._add_mawlid_day("Prophet's Birthday")
        self._add_isra_and_miraj_day("Isra and Mi'raj")
        self._add_ramadan_beginning_day("Start of Ramadan")
        self._add_laylat_al_qadr_day("Laylat al-Qadr")
        self._add_eid_al_fitr_day("Eid al-Fitr")
        self._add_arafah_day("Day of Arafah")
        self._add_eid_al_adha_day("Eid al-Adha")


class Hindu(HolidayBase, HinduCalendarHolidays):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        HinduCalendarHolidays.__init__(self)
        super().__init__(*args, **kwargs)

    def _populate_public_holidays(self) -> None:
        self._add_makar_sankranti("Makar Sankranti")
        self._add_pongal("Pongal")
        self._add_thaipusam("Thaipusam")
        self._add_basant_panchami("Vasant Panchami")
        self._add_maha_shivaratri("Maha Shivaratri")
        self._add_holi("Holi")
        self._add_gudi_padwa("Gudi Padwa")
        self._add_ram_navami("Ram Navami")
        self._add_hanuman_jayanti("Hanuman Jayanti")
        self._add_raksha_bandhan("Raksha Bandhan")
        self._add_janmashtami("Janmashtami")
        self._add_ganesh_chaturthi("Ganesh Chaturthi")
        self._add_onam("Onam")
        self._add_sharad_navratri("Navratri")
        self._add_dussehra("Dussehra")
        self._add_karwa_chauth("Karwa Chauth")
        self._add_diwali("Diwali")
        self._add_govardhan_puja("Govardhan Puja")
        self._add_bhai_dooj("Bhai Dooj")
        self._add_chhath_puja("Chhath Puja")


class Sikh(HolidayBase, HinduCalendarHolidays):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        HinduCalendarHolidays.__init__(self)
        super().__init__(*args, **kwargs)

    def _populate_public_holidays(self) -> None:
        self._add_guru_gobind_singh_jayanti("Guru Gobind Singh Jayanti")
        self._add_hola_mohalla("Hola Mohalla")
        self._add_vaisakhi("Vaisakhi")
        self._add_guru_nanak_jayanti("Guru Nanak Jayanti")


class Jain(HolidayBase, HinduCalendarHolidays):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        HinduCalendarHolidays.__init__(self)
        super().__init__(*args, **kwargs)

    def _populate_public_holidays(self) -> None:
        self._add_mahavir_jayanti("Mahavir Jayanti")
        self._add_samvatsari_parva("Samvatsari")


class Buddhist(HolidayBase, BuddhistCalendarHolidays, ChineseCalendarHolidays):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        BuddhistCalendarHolidays.__init__(self)
        ChineseCalendarHolidays.__init__(self)
        super().__init__(*args, **kwargs)

    def _populate_public_holidays(self) -> None:
        self._add_vesak("Vesak")
        self._add_chinese_birthday_of_buddha("Buddha's Birthday (Chinese calendar)")


class ChineseCalendar(HolidayBase, ChineseCalendarHolidays):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        ChineseCalendarHolidays.__init__(self)
        super().__init__(*args, **kwargs)

    def _populate_public_holidays(self) -> None:
        self._add_chinese_new_years_eve("Lunar New Year's Eve")
        self._add_chinese_new_years_day("Lunar New Year")
        self._add_qingming_festival("Qingming Festival")
        self._add_dragon_boat_festival("Dragon Boat Festival")
        self._add_mid_autumn_festival("Mid-Autumn Festival")
        self._add_double_ninth_festival("Double Ninth Festival")
        self._add_dongzhi_festival("Winter Solstice Festival")


FAITHS: dict[str, type[HolidayBase]] = {
    "Christian": Christian, "Catholic": Catholic, "Orthodox": Orthodox, "Jewish": Jewish, "Islamic": Islamic,
    "Hindu": Hindu, "Sikh": Sikh, "Jain": Jain, "Buddhist": Buddhist, "Chinese": ChineseCalendar,
}
"""Religion (the calendar's key and name) -> its entity. "Chinese" is the Chinese lunar calendar's festivals."""
