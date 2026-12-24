"""Which text blocks of a post's image are watermarks: the name of a group or an author put on the picture; and which
are noise: the likes, dates and times of a screenshot.

Such a block is no good for memes: neither replaced on a base post nor taken from a donor. Baking leaves
them out (bake.py, the "skip_watermarks" option), and with them the posts that have no other text.

Both go by the text. The annotator's own "watermark" kind (annotations.block_kind) goes by size and
place: small text at the image's top or bottom edge; those blocks never get here. Neither do those with hardly any
letters, its "junk", like "4,3K".
"""
import re

VERSION = 3  # raise it when what's found here changes: the bakes made with the old one aren't used any more

# The text recognition mixes up letters that look the same: "ТГК:" may have a Latin T and K, or a Greek Γ. So both
# the texts and what's looked for in them have just one of each such pair.
_ALIKE = str.maketrans("авекмнорстухγ", "abekmhopctyxг")
MARKS = tuple(m.translate(_ALIKE) for m in ("@", "тг:", "тгк:", "vk.ru", "vk.com"))

# A text with a time, a date or a count in it is noise if at most this share of its letters and digits is something
# else. Tuned on real memes: from about 0.2 on it's captions, like "СКОРО 1 СЕНТЯБРЯ" or a list of alarms.
NOISE_LEFT = 0.15

_L = r"[^\W\d_]"     # a letter
_END = rf"(?!{_L})"  # of a word
_TH = "(?:st|nd|rd|th)?"
_NUM = r"\d[\d.,]{0,12}"  # bounded, as the other parts are: no long text takes long
_DAY = r"(?:(?:сегодня|вчера|today|yesterday),?\s{0,2}(?:(?:в|at)\s)?)?"
_MONTH = ("(?:янв(?:ар[ья])?|фев(?:р|рал[ья])?|мар(?:т|та)?|апр(?:ел[ья])?|ма[йя]|ию[нл][ья]?|авг(?:уста?)?|сент?(?:ябр[ья])?|"
          "окт(?:ябр[ья])?|ноя(?:б|бр[ья])?|дек(?:абр[ья])?|jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|"
          "aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)")
_UNIT = "(?:сек(?:унд[уы]?)?|мин(?:ут[уы]?)?|час(?:а|ов)?|дн(?:я|ей)?|день|нед(?:ел[юиь])?|мес(?:яц(?:а|ев)?)?|года?|лет)"
_WEEKDAY = ("(?:пн|вт|ср|чт|пт|сб|вс|понедельник|вторник|среда|четверг|пятница|суббота|воскресенье|"
            "mon|tue|wed|thu|fri|sat|sun)")


def _compile(*patterns: str) -> re.Pattern:
    return re.compile("|".join(patterns).translate(_ALIKE))


_STAMP = _compile(
    rf"{_DAY}\d{{1,2}}:\d\d(?::\d\d)?(?:\s?[ap]m{_END})?", rf"{_DAY}\d{{1,2}}\s?[ap]m{_END}",       # 13:07, вчера в 20:30, 4 PM
    r"\d{1,2}([./])\d{1,2}\1\d{2,4}",                                                               # 10/05/2017
    rf"{_DAY}\d{{1,2}}{_TH}\s{{0,2}}{_MONTH}{_END}\.?(?:,?\s{{0,2}}\d{{4}})?",                       # 8 июля 2020
    rf"(?<!{_L}){_MONTH}\.?\s{{0,2}}\d{{1,2}}{_TH}(?!\d)(?:,?\s{{0,2}}\d{{4}})?",                    # May 19, 2024
    rf"(?<!{_L}){_MONTH}\.?\s{{0,2}}\d{{4}}",                                                        # ноября 2016
    rf"{_NUM}(?:[kм]| ?(?:тыс|млн)\.?)? ?(?:views?|likes?|просмотр(?:а|ов)?|лайк(?:а|ов)?){_END}",    # 12.6K views
    rf"(?<!{_L})(?:просмотров|(?:мне )?нравится):?\s{{0,2}}\d{{1,20}}",                               # Мне нравится 943
    rf"\d{{1,3}}\s?{_UNIT}\sназад{_END}", rf"\d{{1,3}}\s?(?:[a-z]|min|hours?|days?)\sago{_END}",     # 16 мин назад
    rf"{_NUM}(?:[kм](?![^\W_])| ?(?:тыс|млн|нед|дн|мин|сек){_END})",                                  # 2,2K; 1,3 тыс.
)
_FILLER = _compile(r"\d+", rf"(?<!{_L})(?:{_WEEKDAY}|{_L}){_END}")  # what there may be around those: icons are read as letters
_PLAIN = re.compile(rf"(?=.*\d)(?:[\d\s.,]|(?<!{_L}){_L}{_END})+", re.DOTALL)
_SYMBOL = re.compile(r"[^\W_]")
_DIGIT = re.compile(r"\d")


def _fold(text: str) -> str:
    return text.casefold().translate(_ALIKE)


def is_watermark(block: dict, entry: dict) -> bool:
    """block: a text block of the entry (annotations.py); the entry has the image's size and other blocks."""
    text = _fold(block["text"])
    return any(m in text for m in MARKS)


def is_noise(block: dict) -> bool:
    """Nothing but numbers, commas, dots and single letters, like "54 4,4K 51,2K" (without any number it's no noise:
    "R.I.P", or a word written downwards); or a time, a date or a count, like "8 июля 2020, 13:07" or
    "1,3 тыс. просмотров", with hardly anything else (NOISE_LEFT): those may also be a part of a normal text."""
    text = _fold(block["text"])
    if not _DIGIT.search(text):  # all that's below needs one: most texts are done with here
        return False
    if _PLAIN.fullmatch(text):
        return True
    rest, found = _STAMP.subn(" ", text)
    left = len(_SYMBOL.findall(_FILLER.sub(" ", rest)))
    return found > 0 and left <= NOISE_LEFT * len(_SYMBOL.findall(text))
