# Accessibility, search and audio description

Search improvements include canonical URLs, descriptive titles, crawlable static title/language pages, breadcrumbs and truthful WebSite/WebPage/Movie/TVSeries structured data. They do not guarantee search position. No ratings or offers are invented.

The dashboard uses native controls, visible focus, a skip link, debounced result announcements and deliberate focus recovery after removing cards. The single-character search shortcut is opt-in. Analytics consent remains opt-in and its notice is inline to avoid covering focus.

Title search and its keyboard suggestions use the same local matcher. Exact, prefix and substring matches rank before matches containing all query words, even when those words appear in another subtitle order. Exact joined words can be separated into two to four whole title words (at least three letters per part, joined token length 8–32), so both `TheNikamStory` and `the nikam story` can find a title containing those words. No title-specific spelling override is required.

If the selected platform, audio, type and other filters leave no normal matches, the matcher can return similar spellings. Latin-letter tokens of five or six characters allow one insertion, deletion, substitution or adjacent transposition; tokens of seven to 32 allow two, with at most two edits across the query. Numeric and shorter tokens stay literal. Loose matching is limited to queries of at most 128 normalized characters and eight words. Longer queries retain literal matching. Both results and suggestions identify similar matches, and choosing a suggestion selects its exact catalogue ID. Search never changes a title's identity, saves, availability or source evidence and makes no movie API requests.

`data/audio-description.json` contains manually reviewed official provider-page reports. Reports attach only to the exact Netflix provider ID and media type. Ordinary audio, subtitles and TMDB metadata never imply audio description. Reports older than 30 days are excluded from the dashboard. Public Netflix pages may regionalize; India playback is explicitly unverified. The static directory retains dated evidence and asks readers to check older reports directly.

Automated tests cover trusted source identity, expiry, safe structured data, semantic HTML, filters and consent. Local axe scans and keyboard checks complement them. These checks do not establish WCAG conformance; blind-user and screen-reader testing remain needed.
