-- GE500 migration 005: privacy-preserving traffic counters.
--
-- Aggregate counts only. No IP address, no user agent, no cookie, no identifier
-- of any kind is stored, so no individual visitor can be distinguished or
-- followed between pages. The counter cannot answer "who visited"; only "how
-- many times was this kind of page rendered today".
CREATE TABLE page_views (
    date       date NOT NULL,
    route      text NOT NULL,   -- normalised route pattern, e.g. '/item/[id]'
    views      bigint NOT NULL DEFAULT 0,
    PRIMARY KEY (date, route)
);
CREATE INDEX idx_page_views_date ON page_views (date DESC);
