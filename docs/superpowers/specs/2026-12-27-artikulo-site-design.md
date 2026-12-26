# Artikulo: site design

Date: 2026-12-27
Status: approved 2026-12-27
Parent: [Philippine labor law assistant](2026-12-25-ph-labor-law-rag-design.md), step 7 of its build order.
Replaces the look and page structure of [the dismissal question page](2026-12-26-dismissal-page-design.md). Its limits, privacy rules and quote checks stay.
Mockup: [home](2026-12-27-artikulo-mockup/index.html), [answer](2026-12-27-artikulo-mockup/answer.html), [article](2026-12-27-artikulo-mockup/article.html). It is the reference for layout, color and type.

Items marked **[call]** are choices made while writing this document. The project owner has not confirmed them.

## Purpose

A worker who lost a job needs two things to talk to HR or DOLE: what the law says, and the article number to quote. The number is the hard part, because the Labor Code was renumbered in 2015. Contracts, forums and older copies still use the old numbers, and 172 old numbers now belong to a different article than before.

Artikulo is a small law book for that worker. It answers a question, shows the exact words it relied on, and lets anyone look up an article by its old or new number.

## Goals

1. Give the app a name, a header, and pages for asking, reading the law, getting help, and learning how it works.
2. Show the old and new number together wherever an article appears.
3. Offer every page and app message in Tagalog and English.
4. Keep article pages free of AI, so they work when the AI is down or over its limit.
5. Work on a 320 px wide phone, with a keyboard, with a screen reader, and without JavaScript.

## Non-goals

- Translating the law. It stays in English, as published. The app adds a plain Tagalog and English line to nine dismissal articles.
- Translating an answer after it is written. An answer uses the language of the question.
- The evaluation results page. It comes after the scores exist, and nothing on the site mentions it before then.
- Wages and leave answers, accounts, saved questions, analytics, dark mode, and deployment.

## What would make this a failure

- A visitor quotes an old number as if it were current.
- The app's explanation can be mistaken for the words of the law.
- The help page sends someone to a wrong number or address.
- Switching the language loses an answer.

## Approaches

| Approach | Trade-off |
|---|---|
| **Law book (chosen by the owner)** | The numbers and the page margin carry the identity. It needs the most new layout work. |
| Cleaner form | Keeps the blue form and removes its decoration. Less work, less distinct. |

For two languages, three ways were considered:

| Way | Trade-off |
|---|---|
| **The server writes one language and carries the other beside each text (chosen) [call]** | A small script swaps them in place, so an answer stays on screen. Pages are slightly larger. |
| The server writes one language only | Smallest pages, but switching on an answer page would lose the answer or spend another AI call. |
| Separate addresses such as `/en/` | Good for search engines, but doubles every address and has the same problem on answers. |

## Pages

| Address | Page | Notes |
|---|---|---|
| `/` | Ask | Question form, then the nine dismissal articles and the number box |
| `/` (after sending) | Answer, follow-up question, or no answer | Never stored by the browser |
| `/law` | The law | Number box, the nine dismissal articles, then all 319 articles in number order |
| `/law?number=282` | Number lookup | One match opens that article. Two matches show both, so the visitor chooses. |
| `/law/297`, `/law/old-130` | One article | `old-` marks an article that has only a former number |
| `/help` | Get help | How to reach DOLE and what to prepare |
| `/about` | About | Coverage, sources, how answers are made, privacy |
| any other | Page not found | Same header, with links to Ask and The law |

An article number may appear in an address. A question never does.

The three example questions leave the home page. The list of articles shows what the site covers, and the approved mockup has no examples. **[call]**

### Header and footer

The header has the name, four links and the language switch. The current page is underlined. The footer has the legal notice and the date the laws were last checked.

The default language is Tagalog. The choice is kept in a cookie named `lang` for a year. Without JavaScript the switch is a normal form that reloads the page, and on an answer page it returns to Ask.

### Ask

As in the mockup. A follow-up question uses the same cover: the AI's question is the headline, the visitor's first question is shown under it, and the box takes the reply. Errors appear above the box and keep what was typed.

### Answer

1. The visitor's question, and the date the law was applied for.
2. The short answer, large. Over 160 characters it uses a smaller size, so a long answer does not fill the screen. **[call]**
3. One section per article. Each article appears once, even when several points rely on it. **[call]**
4. What the answer assumes, and what to do next.

In each section the app's explanation is in the margin and the law is in the main column, with the words relied on highlighted.

- One explanation sits beside its highlight on a wide screen. Several explanations, or a browser without this feature, put them at the top of the margin. On a phone they come before the article.
- An article of up to 2,100 characters is shown whole. A longer one shows only the paragraphs with highlights, with "Read the whole article" to open the rest in place.
- The highlight covers whole sentences, plus the line that opens a list. This is the rule the current quote check already uses.
- An article that is no longer in force says so above its text.

### No written answer

The reason takes the place of the short answer, followed by up to five articles that may be related. A refusal shows its reason and links to Get help and The law, without articles.

A question that names an article shows that article first. If the AI was unavailable, the reason comes after the articles with a "Try again" button. Today it is a large notice above the article the visitor asked for.

### Article

As in the mockup, for all 319 articles.

- The old number is crossed out beside the new one. An article without an old number shows only its number.
- If the old number now belongs to another article, a note says which one and links to it. If this article's own number used to belong to another article, a second note links to that one.
- If the text mentions an old number, a note gives today's number. Article 292 says "notice under Article 283", so its note says that Article 283 is now 298. The data already holds these links: the rule was tried on every article and finds 21 such mentions, lists of numbers included. A list with a number that matches no link gets no note, because it was renumbered another way (Article 41). An answer shows this note too. Mentions it cannot match get no note.
- Tabs link to the five articles before and after.
- An article that has ended says so in red, before its text.

### Get help

Only facts read on official pages on December 27, 2026:

| Fact | Source |
|---|---|
| DOLE hotline 1530, open 24/7 | [DOLE ARMS](https://arms.dole.gov.ph/) |
| A Request for Assistance can be filed and tracked online at DOLE ARMS. The form asks for a name, birth date and an active Philippine mobile number. | [DOLE ARMS](https://arms.dole.gov.ph/) |
| It can also be filed at DOLE regional and provincial offices, NCMB branches, and NLRC regional arbitration branches | [DOLE ARMS](https://arms.dole.gov.ph/) |
| It starts a 30-day mandatory conciliation-mediation | [NCMB](https://ncmb.gov.ph/single-entry-approach-sena/) |
| An issue that is not settled is referred to the office with authority over it | [DOLE Department Order 249-25](https://ncmb.gov.ph/wp-content/uploads/2026/02/DO249-.pdf) |

Older pages and news articles give the hotline as 1349. No official page that could be opened says whether 1530 replaced it, so the site shows only 1530.

DOLE's main site, NLRC and the Public Attorney's Office refused automated visits. Fees, filing deadlines, office addresses and free legal help are therefore unconfirmed. The page tells visitors to ask DOLE about fees and deadlines. The owner should open those sites once and confirm or add the missing facts before release.

The list of things to prepare is the app's own suggestion and is labeled that way.

### About

Coverage, sources, how an answer is made, what can go wrong, privacy, and a link to the source code. It says there are two cookies: today's question count and the chosen language.

## Look

- **Type:** the law, article numbers and headlines in Besley. The app's own words in Libre Franklin. A visitor can always tell who is speaking.
- **Color:** cover blue `#20307a`, ink `#172259`, white paper. Yellow `#ffe45c` marks words of the law that an answer relies on. Red `#c3132f` is only for old numbers and law that has ended.
- **Boldness in one place:** the number pair. No cards, shadows, icons or decorative lines.
- **Icon:** a blue square with three white lines, the middle one yellow, like a highlighted page.
- **Print:** an answer or article prints in black on white. Highlights become underlines, and the header links, buttons and tabs are left out.

## Words

Plain words for people without a technical or legal background. No provider names. Dates are written as "December 1, 2026" in both languages.

A fluent Tagalog speaker should read this whole section before release.

### Messages

| When | Tagalog | English |
|---|---|---|
| Pay or leave question | Pagkawala ng trabaho lang ang sakop ng Artikulo. Hindi pa nito masasagot ang mga tanong tungkol sa sahod o leave. | Artikulo only covers losing your job. It cannot answer questions about pay or leave yet. |
| Outside the Labor Code | Pagkawala ng trabaho sa ilalim ng Labor Code lang ang sakop ng Artikulo. Baka ibang batas, DOLE order o desisyon ng korte ang para sa tanong mo. | Artikulo only covers losing your job under the Philippine Labor Code. Another law, a DOLE order or a court ruling may apply to your question. |
| Law does not settle it | Hindi malinaw na nasasagot ng mga artikulong narito ang tanong mo. Baka may ibang batas, DOLE order o desisyon ng korte para dito. | The articles here do not clearly answer your question. Another law, a DOLE order or a court ruling may apply. |
| Daily AI limit | Naabot na ang limit ng mga sagot sa ngayon. Subukan ulit mamaya. | We have reached the limit for written answers for now. Please try again later. |
| AI unavailable | Hindi kami makagawa ng sagot ngayon. Subukan ulit mamaya. | We cannot write an answer right now. Please try again later. |
| Minute limit | Maraming nagtatanong ngayon. Subukan ulit pagkalipas ng {n} segundo. | Too many people are asking right now. Please try again in {n} seconds. |
| Quote check failed | May nagawang sagot, pero hindi namin ito naitugma sa eksaktong salita ng batas, kaya hindi namin ito ipinapakita. | We wrote an answer but could not match it to the exact words of the law, so we are not showing it. |
| Related articles follow | Baka may kinalaman ang mga artikulong ito. Hindi lahat ay para sa iyo. | These articles may be related. Not all of them apply to you. |
| No article found | Wala kaming nahanap na katugmang artikulo. Baka makatulong kung magtatanong ka sa English. | We did not find a matching article. Asking in English may help. |
| Date not covered | {date} ang petsa sa tanong mo. Mga petsang {start} hanggang {today} lang ang sakop ng Artikulo. | The date in your question is {date}. Artikulo covers dates from {start} to {today}. |
| Date in the future, added | Ilagay ang petsa ngayon para makita ang batas sa kasalukuyan. | Enter today's date to see the law as it stands now. |
| Unknown article number | Walang Labor Code article na may numerong {n} dito. | Artikulo has no Labor Code article numbered {n}. |
| More than ten numbers | Ang unang 10 numero lang ng artikulo ang ipinapakita. | Only the first 10 article numbers are shown. |
| Empty question | Isulat muna ang nangyari. | Please write what happened first. |
| Empty reply | Isulat muna ang sagot mo. Kung hindi mo alam, sabihin mo lang. | Please write your reply first. If you do not know, say so. |
| Too long | Paikliin ito sa 1,000 karakter o mas maikli. | Please shorten this to 1,000 characters or fewer. |
| Bad date | Mukhang mali ang petsa. Pakitingnan ito, o iwanang blangko. | That date does not look right. Please check it, or leave it empty. |
| Fifth question used | {n} na ang tanong mo ngayong araw. Bumalik ka bukas. | You have asked {n} questions today. Please come back tomorrow. |
| Someone else is asking | May ibang tanong na tinitingnan ngayon. Subukan ulit pagkalipas ng isang minuto. | Someone else's question is being checked. Please try again in a minute. |
| App error | May nangyaring problema sa amin. Subukan ulit. | Something went wrong on our side. Please try again. |
| Page not found | Wala ang pahinang ito. | This page does not exist. |
| Waiting | Tinitingnan ang batas | Checking the law |

### Law labels

| When | Tagalog | English |
|---|---|---|
| In force | May bisa mula {date}. | In force since {date}. |
| Repealed | Tinanggal na. Hindi na ito batas mula {date}. | Repealed. This is no longer the law since {date}. |
| Superseded | Pinalitan ng mas bagong bersyon noong {date}. Wala sa Artikulo ang bersyong iyon. | Replaced by a newer version on {date}. Artikulo does not have that version. |
| Suspended | Suspendido. Hindi ito ang batas sa ngayon. | Suspended. This is not the law right now. |
| Old number reused | Iba na ang Article {old} ngayon: {title}. | Article {old} is a different article now: {title}. |
| Own number reused | Kung bago mag-2015 ang papel mo, ang Article {n} doon ay Article {new} na ngayon: {title}. | If your papers are from before 2015, their Article {n} is now Article {new}: {title}. |
| The article a note leads to has ended (added to the note) | Wala na ito sa bisa. | That article is no longer in force. |
| Own number belonged to an ended article | Kung bago mag-2015 ang papel mo, ibang artikulo ang Article {n} doon, at wala na ito sa bisa: {title}. | If your papers are from before 2015, their Article {n} is a different article that is no longer in force: {title}. |
| Old number in the text | Ang Article {old} na binanggit dito ay Article {new} na ngayon. | The Article {old} mentioned here is now Article {new}. |
| Two matches | Dalawang artikulo ang may numerong {n}. Alin ang hanap mo? | Two articles have the number {n}. Which one do you need? |
| Label: number today | {n} ngayon | {n} today |
| Label: number before | {n} bago mag-2015 | {n} before 2015 |

### The nine dismissal articles

| Article | Tagalog | English |
|---|---|---|
| 292 | Ang karapatan mo sa written notice at sa pagdinig bago ka tanggalin | Your right to a written notice and to be heard before you are fired |
| 294 | Ang karapatan mong manatili sa trabaho, at ang makukuha mo kung mali ang pagtanggal | Your right to keep your job, and what you get if the firing was wrong |
| 295 | Kailan ka itinuturing na regular | When you count as a regular employee |
| 296 | Ang anim na buwang probation | The six-month probation |
| 297 | Mga dahilan kung bakit ka puwedeng tanggalin | The reasons you can be fired for |
| 298 | Pagsasara, retrenchment at redundancy | Closing, retrenchment and redundancy |
| 299 | Pagtanggal dahil sa sakit | Losing your job because of illness |
| 300 | Kapag ikaw ang aalis | When you are the one leaving |
| 301 | Kapag pansamantalang nahinto ang trabaho | When work stops for a while |

### Get help text

| Part | Tagalog | English |
|---|---|---|
| Heading | Humingi ng tulong sa DOLE | Get help from DOLE |
| Intro | Libre magtanong dito, pero ang DOLE ang makakatulong sa mismong kaso mo. | You can ask here for free, but DOLE is the one that can help with your actual case. |
| Call | Tumawag sa 1530. Bukas ito araw at gabi. | Call 1530. It is open day and night. |
| File online | Mag-file ng Request for Assistance sa DOLE ARMS. Kailangan ang pangalan, petsa ng kapanganakan at gumaganang Philippine mobile number mo. | File a Request for Assistance at DOLE ARMS. You need your name, birth date and an active Philippine mobile number. |
| In person | Puwede ring mag-file sa DOLE regional o provincial office, sa NCMB, o sa NLRC regional arbitration branch. | You can also file at a DOLE regional or provincial office, at the NCMB, or at an NLRC regional arbitration branch. |
| What happens | May 30 araw para magkasundo kayo ng employer mo, sa tulong ng isang opisyal. Kung hindi kayo magkasundo, ipapasa ang kaso sa tamang opisina. | You and your employer have 30 days to reach an agreement with an officer's help. If you do not agree, the case is referred to the right office. |
| Ask them | Itanong sa DOLE kung may bayad at kung hanggang kailan ka puwedeng mag-file. | Ask DOLE about any fees and how long you have to file. |
| Prepare, heading | Ihanda ang mga ito (mungkahi namin, hindi opisyal na listahan) | What to prepare (our suggestion, not an official list) |
| Prepare, items | Mga numero ng artikulo na nakita mo rito; kontrata, payslip at ID; sulat o mensahe tungkol sa pagtanggal; petsa ng simula at huling araw mo; pangalan at address ng employer | Article numbers you found here; your contract, payslips and ID; letters or messages about the dismissal; your first and last day; your employer's name and address |
| Checked | Sinuri ang mga detalyeng ito noong December 27, 2026. | These details were checked on December 27, 2026. |

### About text

| Part | Tagalog | English |
|---|---|---|
| Heading | Tungkol sa Artikulo | About Artikulo |
| Coverage | Sinasagot ng Artikulo ang mga tanong tungkol sa pagkawala ng trabaho sa private sector, para sa mga petsa mula {start}. Hindi nito sakop ang mga empleyado ng gobyerno, kasambahay, seafarer at OFW. | Artikulo answers questions about losing a private-sector job, for dates from {start}. It does not cover government employees, domestic workers, seafarers or overseas workers. |
| Sources | Galing ang batas sa DOLE Labor Code, 2022 edition. Galing sa Lawphil ang ilang artikulong wala na sa bisa. | The law comes from the DOLE Labor Code, 2022 edition. Some articles that are no longer in force come from Lawphil. |
| How | Hinahanap namin ang mga artikulong may kinalaman sa tanong mo. AI ang nagsusulat ng paliwanag. Ipinapakita lang namin ito kung nasa batas talaga ang mga salitang pinagbatayan. | We find the articles related to your question. AI writes the explanation. We show it only when the words it relied on are really in the law. |
| Limits | Puwede pa ring magkamali ang paliwanag. Basahin ang batas sa tabi nito. Hindi kasama ang mga desisyon ng korte. | The explanation can still be wrong. Read the law beside it. Court rulings are not included. |
| Privacy | Ipinapadala ang tanong mo sa AI ng ibang kumpanya para masagot. Hindi namin ito sine-save. Dalawang cookie lang ang gamit namin: bilang ng tanong mo ngayong araw, at ang napili mong wika. | Your question is sent to another company's AI to be answered. We do not save it. We use only two cookies: how many questions you asked today, and the language you chose. |
| Code | Bukas sa lahat ang code ng Artikulo. | Artikulo's code is open to everyone. |

Row headings on both pages:

| Page | Tagalog | English |
|---|---|---|
| Get help | Tumawag | Call |
| Get help | Mag-file online; Buksan ang DOLE ARMS | File online; Open DOLE ARMS |
| Get help | Pumunta sa opisina | Go in person |
| Get help | Ano ang mangyayari | What happens |
| About | Ano ang sakop | What it covers |
| About | Saan galing ang batas | Where the law comes from |
| About | Paano ginagawa ang sagot | How an answer is made |
| About | Ano ang puwedeng magkamali | What can go wrong |
| About | Privacy mo | Your privacy |
| About | Code; Tingnan ang code | Code; See the code |

Every other label uses the wording in the mockup.

## Constraints

- FastAPI, Jinja and plain CSS and JavaScript. No new dependency, no build step.
- Everything is served by the app itself. Links go out, but nothing loads from another site.
- Peak memory at 512 MB and 0.1 CPU stays under 420,000,000 bytes.
- The question text never reaches a log, an address or an error message.
- Text contrast of at least 4.5 to 1. Tap targets of at least 44 px on phones, except links inside a sentence.

## Known limits

- The date box follows the browser's language, so it may show month/day/year.
- Browsers without CSS anchor positioning show each explanation beside the article's heading.
- An AI follow-up question and answer stay in the visitor's own language when the switch is used.
- Without an AI key, written answers can only be tested with fixed samples.

## Open decisions for the owner

1. **AI provider.** The parent design says to spend nothing and never add a payment card. Gemini credits need billing with a payment method. Groq is free without a card. This design works with either and the build does not wait for it.
2. **The name.** One web search on December 27, 2026 found no app or site called Artikulo for Philippine law. That is not a trademark check.

## Left to the builder

File layout, function names, test names, and spacing where the mockup is silent.
