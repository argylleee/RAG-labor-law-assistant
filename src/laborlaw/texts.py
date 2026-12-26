"""Every message of the app, in Tagalog and English."""

from typing import NamedTuple


class Text(NamedTuple):
    fil: str
    en: str

    def format(self, **values: object) -> Text:
        """Fills the blanks. A value that is itself a Text gives each language its own part."""
        fil, en = (
            {k: v[i] if isinstance(v, Text) else v for k, v in values.items()} for i in (0, 1)
        )
        return Text(self.fil.format(**fil), self.en.format(**en))


def join(*texts: Text) -> Text:
    return Text(
        " ".join(text.fil for text in texts if text.fil),
        " ".join(text.en for text in texts if text.en),
    )


# Why there is no written answer
DISMISSAL_ONLY = Text(
    "Pagkawala ng trabaho lang ang sakop ng Artikulo. Hindi pa nito masasagot ang mga tanong "
    "tungkol sa sahod o leave.",
    "Artikulo only covers losing your job. It cannot answer questions about pay or leave yet.",
)
OUT_OF_SCOPE = Text(
    "Pagkawala ng trabaho sa ilalim ng Labor Code lang ang sakop ng Artikulo. Baka ibang batas, "
    "DOLE order o desisyon ng korte ang para sa tanong mo.",
    "Artikulo only covers losing your job under the Philippine Labor Code. Another law, a DOLE "
    "order or a court ruling may apply to your question.",
)
NOT_SETTLED = Text(
    "Hindi malinaw na nasasagot ng mga artikulong narito ang tanong mo. Baka may ibang batas, "
    "DOLE order o desisyon ng korte para dito.",
    "The articles here do not clearly answer your question. Another law, a DOLE order or a court "
    "ruling may apply.",
)
PAUSED = Text(
    "Naabot na ang limit ng mga sagot sa ngayon. Subukan ulit mamaya.",
    "We have reached the limit for written answers for now. Please try again later.",
)
UNAVAILABLE = Text(
    "Hindi kami makagawa ng sagot ngayon. Subukan ulit mamaya.",
    "We cannot write an answer right now. Please try again later.",
)
WAIT = Text(
    "Maraming nagtatanong ngayon. Subukan ulit pagkalipas ng {n} segundo.",
    "Too many people are asking right now. Please try again in {n} seconds.",
)
WAIT_ONE_SECOND = Text(
    "Maraming nagtatanong ngayon. Subukan ulit pagkalipas ng 1 segundo.",
    "Too many people are asking right now. Please try again in 1 second.",
)
UNCITED = Text(
    "May nagawang sagot, pero hindi namin ito naitugma sa eksaktong salita ng batas, kaya hindi "
    "namin ito ipinapakita.",
    "We wrote an answer but could not match it to the exact words of the law, so we are not "
    "showing it.",
)
MATCHING = Text(
    "Baka may kinalaman ang mga artikulong ito. Hindi lahat ay para sa iyo.",
    "These articles may be related. Not all of them apply to you.",
)
NONE_FOUND = Text(
    "Wala kaming nahanap na katugmang artikulo. Baka makatulong kung magtatanong ka sa English.",
    "We did not find a matching article. Asking in English may help.",
)
DATE_NOT_COVERED = Text(
    "{date} ang petsa sa tanong mo. Mga petsang {start} hanggang {today} lang ang sakop ng "
    "Artikulo.",
    "The date in your question is {date}. Artikulo covers dates from {start} to {today}.",
)
DATE_IN_FUTURE = Text(
    "Ilagay ang petsa ngayon para makita ang batas sa kasalukuyan.",
    "Enter today's date to see the law as it stands now.",
)
NO_SUCH_ARTICLE = Text(
    "Walang Labor Code article na may numerong {n} dito.",
    "Artikulo has no Labor Code article numbered {n}.",
)
TOO_MANY_NUMBERS = Text(
    "Ang unang {limit} numero lang ng artikulo ang ipinapakita.",
    "Only the first {limit} article numbers are shown.",
)

# What the visitor sent cannot be used
EMPTY_QUESTION = Text("Isulat muna ang nangyari.", "Please write what happened first.")
EMPTY_REPLY = Text(
    "Isulat muna ang sagot mo. Kung hindi mo alam, sabihin mo lang.",
    "Please write your reply first. If you do not know, say so.",
)
TOO_LONG = Text(
    "Paikliin ito sa {limit:,} karakter o mas maikli.",
    "Please shorten this to {limit:,} characters or fewer.",
)
BAD_DATE = Text(
    "Mukhang mali ang petsa. Pakitingnan ito, o iwanang blangko.",
    "That date does not look right. Please check it, or leave it empty.",
)
DAY_LIMIT = Text(
    "{n} na ang tanong mo ngayong araw. Bumalik ka bukas.",
    "You have asked {n} questions today. Please come back tomorrow.",
)
BUSY = Text(
    "May ibang tanong na tinitingnan ngayon. Subukan ulit pagkalipas ng isang minuto.",
    "Someone else's question is being checked. Please try again in a minute.",
)
APP_ERROR = Text(
    "May nangyaring problema sa amin. Subukan ulit.",
    "Something went wrong on our side. Please try again.",
)
NOT_FOUND = Text("Wala ang pahinang ito.", "This page does not exist.")

# Labels of an article
IN_FORCE = Text("May bisa mula {date}.", "In force since {date}.")
REPEALED = Text(
    "Tinanggal na. Hindi na ito batas mula {date}.",
    "Repealed. This is no longer the law since {date}.",
)
SUPERSEDED = Text(
    "Pinalitan ng mas bagong bersyon noong {date}. Wala sa Artikulo ang bersyong iyon.",
    "Replaced by a newer version on {date}. Artikulo does not have that version.",
)
SUSPENDED = Text(
    "Suspendido. Hindi ito ang batas sa ngayon.",
    "Suspended. This is not the law right now.",
)
OLD_NUMBER_REUSED = Text(
    "Iba na ang Article {old} ngayon: {title}.",
    "Article {old} is a different article now: {title}.",
)
OWN_NUMBER_REUSED = Text(
    "Kung bago mag-2015 ang papel mo, ang Article {n} doon ay Article {new} na ngayon: {title}.",
    "If your papers are from before 2015, their Article {n} is now Article {new}: {title}.",
)
OWN_NUMBER_ENDED = Text(
    "Kung bago mag-2015 ang papel mo, ibang artikulo ang Article {n} doon, at wala na ito sa bisa: "
    "{title}.",
    "If your papers are from before 2015, their Article {n} is a different article that is no "
    "longer in force: {title}.",
)
LINKED_ENDED = Text("Wala na ito sa bisa.", "That article is no longer in force.")
OLD_NUMBER_IN_TEXT = Text(
    "Ang Article {old} na binanggit dito ay Article {new} na ngayon.",
    "The Article {old} mentioned here is now Article {new}.",
)

# Looking up a number
TWO_MATCHES = Text(
    "Dalawang artikulo ang may numerong {n}. Alin ang hanap mo?",
    "Two articles have the number {n}. Which one do you need?",
)
NUMBER_TODAY = Text("{n} ngayon", "{n} today")
NUMBER_BEFORE = Text("{n} bago mag-2015", "{n} before 2015")

DISCLAIMER = Text(
    "Impormasyon ito tungkol sa batas, hindi legal advice. Puwedeng baguhin o dagdagan ng mga "
    "desisyon ng korte ang nakasulat dito. Para sa tulong sa kaso mo, lumapit sa DOLE.",
    "This is legal information, not legal advice. Court rulings can change or add to it. For "
    "help with your case, contact DOLE.",
)

# What each dismissal article is about, in plain words
PLAIN = {
    "lc-292": Text(
        "Ang karapatan mo sa written notice at sa pagdinig bago ka tanggalin",
        "Your right to a written notice and to be heard before you are fired",
    ),
    "lc-294": Text(
        "Ang karapatan mong manatili sa trabaho, at ang makukuha mo kung mali ang pagtanggal",
        "Your right to keep your job, and what you get if the firing was wrong",
    ),
    "lc-295": Text("Kailan ka itinuturing na regular", "When you count as a regular employee"),
    "lc-296": Text("Ang anim na buwang probation", "The six-month probation"),
    "lc-297": Text(
        "Mga dahilan kung bakit ka puwedeng tanggalin", "The reasons you can be fired for"
    ),
    "lc-298": Text("Pagsasara, retrenchment at redundancy", "Closing, retrenchment and redundancy"),
    "lc-299": Text("Pagtanggal dahil sa sakit", "Losing your job because of illness"),
    "lc-300": Text("Kapag ikaw ang aalis", "When you are the one leaving"),
    "lc-301": Text("Kapag pansamantalang nahinto ang trabaho", "When work stops for a while"),
}
