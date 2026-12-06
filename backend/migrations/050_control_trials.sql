CREATE TABLE control_orders (
    draw_code text NOT NULL,
    patch_ref text NOT NULL,
    subject text NOT NULL CHECK (subject IN ('stone','ice')),
    stone_id text NOT NULL,
    ice_round integer NOT NULL CHECK (ice_round > 0),
    requested_by text NOT NULL REFERENCES users(username),
    requested_at timestamptz NOT NULL DEFAULT now(),
    tag text UNIQUE,
    lane_cm integer,
    from_cm integer,
    to_cm integer,
    speed_ms double precision[] CHECK (speed_ms IS NULL OR cardinality(speed_ms) BETWEEN 10 AND 60),
    recorded_at timestamptz,
    PRIMARY KEY (draw_code,patch_ref),
    FOREIGN KEY (draw_code,patch_ref) REFERENCES repair_patches(draw_code,patch_ref),
    CHECK (to_cm IS NULL OR to_cm > from_cm)
);

CREATE TABLE control_assessments (
    draw_code text NOT NULL,
    patch_ref text NOT NULL,
    subject text NOT NULL CHECK (subject IN ('stone','ice')),
    passed boolean NOT NULL,
    best_reference text NOT NULL REFERENCES clean_reference_throws(ref),
    distance double precision NOT NULL CHECK (distance >= 0),
    pass_limit double precision NOT NULL CHECK (pass_limit > 0),
    samples integer NOT NULL CHECK (samples >= 4),
    training_digest text NOT NULL CHECK (length(training_digest) = 64),
    PRIMARY KEY (draw_code,patch_ref),
    FOREIGN KEY (draw_code,patch_ref) REFERENCES control_orders(draw_code,patch_ref)
);
