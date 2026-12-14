CREATE SCHEMA IF NOT EXISTS maple_syrup_watch;
REVOKE ALL ON SCHEMA maple_syrup_watch FROM PUBLIC;

CREATE TABLE IF NOT EXISTS maple_syrup_watch.rule (
    team text NOT NULL,
    principal text NOT NULL,
    user_id text NOT NULL,
    id uuid NOT NULL,
    revision integer NOT NULL CHECK (revision >= 1),
    instrument text NOT NULL,
    currency text NOT NULL,
    comparison text NOT NULL CHECK (comparison IN ('below','above')),
    threshold numeric NOT NULL CHECK (threshold > 0),
    channel text NOT NULL,
    thread_ts text NOT NULL,
    origin text NOT NULL,
    zone text NOT NULL,
    enabled boolean NOT NULL,
    removed boolean NOT NULL DEFAULT false,
    armed boolean NOT NULL DEFAULT true,
    last_observed timestamptz,
    last_hour timestamptz,
    crossing integer NOT NULL DEFAULT 0 CHECK (crossing >= 0),
    PRIMARY KEY (team,principal,id)
);

CREATE TABLE IF NOT EXISTS maple_syrup_watch.observation (
    team text NOT NULL,
    principal text NOT NULL,
    rule_id uuid NOT NULL,
    revision integer NOT NULL,
    hour timestamptz NOT NULL,
    state text NOT NULL CHECK (state IN ('missing','invalid','closed','stale','older','nonmatch','latched','match')),
    skipped_hours integer NOT NULL CHECK (skipped_hours >= 0),
    PRIMARY KEY (team,principal,rule_id,revision,hour),
    FOREIGN KEY (team,principal,rule_id) REFERENCES maple_syrup_watch.rule(team,principal,id)
);

CREATE TABLE IF NOT EXISTS maple_syrup_watch.alert (
    team text NOT NULL,
    principal text NOT NULL,
    rule_id uuid NOT NULL,
    revision integer NOT NULL,
    crossing integer NOT NULL,
    channel text NOT NULL,
    thread_ts text NOT NULL,
    body text NOT NULL,
    observed_at timestamptz NOT NULL,
    source text NOT NULL,
    state text NOT NULL CHECK (state IN ('pending','unconfirmed','delivered','failed','superseded')),
    attempts integer NOT NULL DEFAULT 0 CHECK (attempts BETWEEN 0 AND 4),
    receipt_id text,
    PRIMARY KEY (team,principal,rule_id,revision,crossing),
    FOREIGN KEY (team,principal,rule_id) REFERENCES maple_syrup_watch.rule(team,principal,id)
);
