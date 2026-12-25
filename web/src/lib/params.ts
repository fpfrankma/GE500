/** What visitors put in an address, checked before it reaches the database. */

const MAX_ID = 2 ** 31 - 1; // integer column

/** The item id at the start of "4151-abyssal-whip", or null. */
export function parseItemId(slug: string): number | null {
  const match = /^(\d{1,10})(?:-|$)/.exec(slug);
  const id = match ? Number(match[1]) : 0;
  return id > 0 && id <= MAX_ID ? id : null;
}

/** Whether this is a day of the calendar, written as YYYY-MM-DD. */
export function isDate(text: string): boolean {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(text)) return false;
  const day = new Date(`${text}T00:00:00Z`);
  return !Number.isNaN(day.getTime()) && day.toISOString().slice(0, 10) === text && text >= "0001";
}

/** A search term without control characters (Postgres refuses a NUL). */
export function searchTerm(raw: string): string {
  // eslint-disable-next-line no-control-regex
  return raw.replace(/[\u0000-\u001f\u007f]/g, " ").trim().slice(0, 64);
}

/** The term as a LIKE pattern that means just these characters. */
export function likeEscape(term: string): string {
  return term.replace(/[\\%_]/g, "\\$&");
}
