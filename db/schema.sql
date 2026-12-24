-- Initial PostgreSQL schema. setup_database.py selects the target schema.
-- Account and customer references are opaque identifiers. Keep secrets out.
CREATE TABLE shipments (
    account_ref text NOT NULL,
    awb text NOT NULL,
    customer_ref text NOT NULL,
    brand text NOT NULL,
    PRIMARY KEY (account_ref, awb)
);

-- A shipment can fail more than once. Repeated polls of one NDR share a case.
CREATE TABLE conversations (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    account_ref text NOT NULL,
    awb text NOT NULL,
    ndr_id text NOT NULL,
    reason_code text NOT NULL,
    attempt_no integer NOT NULL CHECK (attempt_no > 0),
    attempted_at timestamptz NOT NULL,
    language text CHECK (language IN ('en', 'hi', 'hinglish', 'ta')),
    state text NOT NULL DEFAULT 'new' CHECK (state IN (
        'new', 'waiting', 'confirming', 'pending', 'handoff', 'resolved', 'closed'
    )),
    operator_id text,
    proposal_version integer NOT NULL DEFAULT 0 CHECK (proposal_version >= 0),
    draft jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(draft) = 'object'),
    contacted_at timestamptz,
    resolved_at timestamptz,
    reminder_due_at timestamptz,
    handoff_due_at timestamptz,
    FOREIGN KEY (account_ref, awb) REFERENCES shipments (account_ref, awb),
    UNIQUE (account_ref, ndr_id),
    -- Actions reference this combination to prevent mixing shipments or accounts.
    UNIQUE (id, account_ref, awb)
);

CREATE TABLE messages (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    conversation_id uuid NOT NULL REFERENCES conversations (id),
    sender text NOT NULL CHECK (sender IN ('customer', 'agent', 'operator')),
    kind text NOT NULL DEFAULT 'chat' CHECK (kind IN ('chat', 'opening', 'reminder', 'stop_ack')),
    masked_text text NOT NULL,
    raw_text text CONSTRAINT messages_raw_text_customer_only CHECK (raw_text IS NULL OR sender = 'customer'),
    operator_text text CHECK (operator_text IS NULL OR sender = 'operator'),
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX messages_by_conversation ON messages (conversation_id, id);
CREATE UNIQUE INDEX one_automatic_message_per_kind
    ON messages (conversation_id, kind) WHERE kind IN ('opening', 'reminder', 'stop_ack');

-- Save the confirmed request before calling the TMS. Retries reuse this row.
CREATE TABLE actions (
    idempotency_key uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    conversation_id uuid NOT NULL,
    account_ref text NOT NULL,
    awb text NOT NULL,
    proposal_version integer NOT NULL CHECK (proposal_version > 0),
    kind text NOT NULL CHECK (kind IN ('reattempt', 'address', 'payment-mode', 'rto', 'opt-out')),
    request_body jsonb NOT NULL CHECK (jsonb_typeof(request_body) = 'object'),
    status text NOT NULL DEFAULT 'pending' CHECK (status IN (
        'pending', 'unverified', 'succeeded', 'rejected'
    )),
    attempt_count integer NOT NULL DEFAULT 0 CHECK (attempt_count >= 0),
    retry_due_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (conversation_id, account_ref, awb)
        REFERENCES conversations (id, account_ref, awb),
    UNIQUE (conversation_id, proposal_version)
);

-- An uncertain write blocks competing changes even across different NDRs.
-- STOP gets its own proposal version and can always proceed.
CREATE UNIQUE INDEX one_unsettled_change_per_shipment
    ON actions (account_ref, awb)
    WHERE status IN ('pending', 'unverified') AND kind <> 'opt-out';

CREATE TABLE opt_outs (
    account_ref text NOT NULL,
    customer_ref text NOT NULL,
    blocked_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (account_ref, customer_ref)
);

-- Store operational events alongside the chat. Use safe event codes only.
CREATE TABLE timeline_events (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    conversation_id uuid NOT NULL REFERENCES conversations (id),
    event_code text NOT NULL,
    occurred_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX events_by_conversation ON timeline_events (conversation_id, id);
