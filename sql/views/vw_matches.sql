
CREATE OR REPLACE VIEW main.vw_matches AS

WITH match_base AS (
    SELECT
        match_id,
        match_date,
        tournament_id,
        tournament_name,
        season_id,
        season_name,
        status,

        home_team_id,
        home_team_name,
        away_team_id,
        away_team_name,

        home_score,
        away_score,

        home_score_current,
        away_score_current,

        home_score_penalties,
        away_score_penalties

    FROM main.matches
)

SELECT
    *,

    -- RESULTADO NO TEMPO NORMAL
    CASE
        WHEN home_score IS NULL OR away_score IS NULL
            THEN NULL
        WHEN home_score > away_score
            THEN 'WIN'
        WHEN home_score < away_score
            THEN 'LOSS'
        ELSE 'DRAW'
    END AS home_result_normal_time,

    CASE
        WHEN home_score IS NULL OR away_score IS NULL
            THEN NULL
        WHEN away_score > home_score
            THEN 'WIN'
        WHEN away_score < home_score
            THEN 'LOSS'
        ELSE 'DRAW'
    END AS away_result_normal_time,

    -- DECISÃO POR PÊNALTIS
    CASE
        WHEN home_score_penalties IS NOT NULL
         AND away_score_penalties IS NOT NULL
            THEN TRUE
        ELSE FALSE
    END AS decided_on_penalties,

    -- RESULTADO FINAL DO MANDANTE
    CASE
        WHEN home_score_penalties IS NOT NULL
         AND away_score_penalties IS NOT NULL
        THEN
            CASE
                WHEN home_score_penalties > away_score_penalties
                    THEN 'WIN'
                WHEN home_score_penalties < away_score_penalties
                    THEN 'LOSS'
                ELSE 'DRAW'
            END
        WHEN home_score IS NULL OR away_score IS NULL
            THEN NULL
        WHEN home_score > away_score
            THEN 'WIN'
        WHEN home_score < away_score
            THEN 'LOSS'
        ELSE 'DRAW'
    END AS home_result_final,

    -- RESULTADO FINAL DO VISITANTE
    CASE
        WHEN home_score_penalties IS NOT NULL
         AND away_score_penalties IS NOT NULL
        THEN
            CASE
                WHEN away_score_penalties > home_score_penalties
                    THEN 'WIN'
                WHEN away_score_penalties < home_score_penalties
                    THEN 'LOSS'
                ELSE 'DRAW'
            END
        WHEN home_score IS NULL OR away_score IS NULL
            THEN NULL
        WHEN away_score > home_score
            THEN 'WIN'
        WHEN away_score < home_score
            THEN 'LOSS'
        ELSE 'DRAW'
    END AS away_result_final

FROM match_base;