# Update calendar (operator-supplied)

The research engine can annotate market moves with the game updates that
shipped near them. That calendar is not part of this repository: it is built
from OSRS Wiki pages, whose text is licensed CC BY-NC-SA 3.0, so each operator
builds and keeps their own copy.

- **Path:** `GE500_UPDATES_CSV`, default `data/osrs_updates.csv` (git-ignored).
- **Without it** everything still runs; event context is simply empty.
- **Source:** the OSRS Wiki
  [Game updates](https://oldschool.runescape.wiki/w/Game_updates) list, which
  gives each update's date and title. Credit the wiki and link the pages used
  if you redistribute a calendar built from it.

## Format

```csv
date,precision,title,category,verified,source_note
2022-01-05,day,Example boss release,boss,true,"OSRS Wiki Game updates list, 2022"
```

| Column | Meaning |
|---|---|
| `date` | ISO date the update went live (UTC game day) |
| `precision` | `day` or `month` |
| `title` | the update's title |
| `category` | free text; `boss` feeds the boss-release check, and `boss`, `combat`, `raid` and `region` the gear-release studies |
| `verified` | `true` only when the date was checked against a primary source |
| `source_note` | where the date came from (more than 10 characters; a test enforces it) |

Anything that labels a date "verified" in its output loads only the
`verified=true` rows (`load_calendar(verified_only=True)`).
