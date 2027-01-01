-- Every rate ever scraped. fd_rates holds only the latest ones.
-- Safe to run more than once.
create table if not exists fd_rates_history (
    id              bigint generated always as identity primary key,
    bank_id         bigint       not null references banks (id),
    tenure_label    text         not null,
    tenure_days_min integer      not null,
    tenure_days_max integer      not null,
    general_rate    numeric(5,2) not null,
    senior_rate     numeric(5,2) not null,
    scraped_at      timestamptz  not null,
    check (tenure_days_min <= tenure_days_max),
    unique (bank_id, tenure_label, scraped_at)
);

create index if not exists fd_rates_history_bank_time
    on fd_rates_history (bank_id, scraped_at);

-- No policies: only the backend's service key can use this table.
alter table fd_rates_history enable row level security;
