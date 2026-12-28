MIGRATIONS = {
    1: (
        """
        CREATE TABLE IF NOT EXISTS candle_files (
            instrument TEXT NOT NULL,
            month TEXT NOT NULL,
            version INTEGER NOT NULL,
            relative_path TEXT NOT NULL,
            candle_format_version INTEGER NOT NULL,
            signature TEXT NOT NULL,
            candle_count INTEGER NOT NULL,
            first_ts INTEGER NOT NULL,
            last_ts INTEGER NOT NULL,
            price_scale INTEGER NOT NULL,
            timezone TEXT NOT NULL,
            clock_offset_minutes INTEGER NOT NULL,
            origin TEXT NOT NULL,
            imported_at TEXT NOT NULL,
            PRIMARY KEY (instrument, month)
        )
        """,
    ),
    2: (
        """
        CREATE TABLE tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            type TEXT NOT NULL,
            strategy TEXT NOT NULL,
            instrument TEXT NOT NULL,
            state TEXT NOT NULL CHECK (
                state IN (
                    'queued', 'running', 'paused', 'done', 'failed', 'cancelled'
                )
            ),
            created_at TEXT NOT NULL,
            started_at TEXT,
            finished_at TEXT,
            pending_request TEXT CHECK (
                pending_request IS NULL OR pending_request IN ('pause', 'cancel')
            ),
            failure_code TEXT,
            failure_message TEXT,
            configuration_json TEXT,
            code_signature TEXT,
            holdout_cut TEXT,
            candle_signature TEXT,
            total_rounds INTEGER,
            result_folder TEXT
        )
        """,
        """
        CREATE TABLE rounds (
            task_id INTEGER NOT NULL REFERENCES tasks (id) ON DELETE CASCADE,
            round_number INTEGER NOT NULL,
            round_key TEXT NOT NULL,
            state TEXT NOT NULL,
            started_at TEXT,
            finished_at TEXT,
            end_reason TEXT,
            tests INTEGER,
            discarded_tests INTEGER,
            tests_with_good_region INTEGER,
            good_region_count INTEGER,
            stored_region_count INTEGER,
            lines INTEGER,
            lines_to_scan INTEGER,
            elapsed_seconds REAL,
            last_find_test INTEGER,
            find_count INTEGER,
            regions_evaluated INTEGER,
            tests_without_acceptable_region INTEGER,
            sharpe_count INTEGER,
            sharpe_mean REAL,
            sharpe_variance REAL,
            sharpe_best REAL,
            PRIMARY KEY (task_id, round_number)
        )
        """,
        """
        CREATE TABLE attempts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            strategy TEXT NOT NULL,
            instrument TEXT NOT NULL,
            attempt_date TEXT NOT NULL,
            task_id INTEGER NOT NULL,
            round_number INTEGER NOT NULL,
            type TEXT NOT NULL,
            tests INTEGER NOT NULL,
            regions_evaluated INTEGER NOT NULL,
            tests_without_acceptable_region INTEGER NOT NULL,
            sharpe_count INTEGER NOT NULL,
            sharpe_mean REAL,
            sharpe_variance REAL,
            sharpe_best REAL,
            UNIQUE (task_id, round_number)
        )
        """,
        """
        CREATE TABLE pending_task_folders (
            task_id INTEGER PRIMARY KEY
        )
        """,
        """
        CREATE TABLE task_candle_files (
            task_id INTEGER NOT NULL REFERENCES tasks (id) ON DELETE CASCADE,
            instrument TEXT NOT NULL,
            month TEXT NOT NULL,
            version INTEGER NOT NULL,
            relative_path TEXT NOT NULL,
            signature TEXT NOT NULL,
            candle_format_version INTEGER NOT NULL,
            candle_count INTEGER NOT NULL,
            first_ts INTEGER NOT NULL,
            last_ts INTEGER NOT NULL,
            price_scale INTEGER NOT NULL,
            timezone TEXT NOT NULL,
            clock_offset_minutes INTEGER NOT NULL,
            PRIMARY KEY (task_id, instrument, month)
        )
        """,
    ),
    3: ("ALTER TABLE pending_task_folders ADD COLUMN result_folder TEXT",),
    4: (
        "ALTER TABLE tasks ADD COLUMN request_json TEXT",
        "ALTER TABLE tasks ADD COLUMN click_configuration_json TEXT",
        "ALTER TABLE tasks ADD COLUMN run_requested INTEGER NOT NULL DEFAULT 0 "
        "CHECK (run_requested IN (0, 1))",
    ),
    5: (
        """
        CREATE TABLE family_joins (
            task_id INTEGER NOT NULL REFERENCES tasks (id) ON DELETE CASCADE,
            timeframe TEXT NOT NULL,
            state TEXT NOT NULL CHECK (
                state IN ('waiting', 'queued', 'running', 'ready', 'failed')
            ),
            min_equal_trades REAL,
            line_count INTEGER,
            family_count INTEGER,
            updated_at TEXT,
            failure_code TEXT,
            failure_message TEXT,
            PRIMARY KEY (task_id, timeframe)
        )
        """,
    ),
}
