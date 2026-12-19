CREATE OR REPLACE VIEW main.vw_brasileirao_team_round AS

WITH season_matches AS (
    SELECT
        tm.match_id,
        tm.match_date,
        tm.tournament_id,
        tm.tournament_name,
        tm.season_id,
        tm.season_name,
        tm.team_id,
        tm.team_name,
        tm.venue,
        tm.goals_scored,
        tm.goals_conceded,
        tm.result_normal_time,
        tm.points,
        m.round
    FROM main.vw_team_match AS tm
    INNER JOIN main.matches AS m
        ON tm.match_id = m.match_id
    WHERE
        tm.tournament_id IN (325, 390)
        AND LOWER(tm.status) = 'finished'
        AND tm.result_normal_time IN ('WIN', 'DRAW', 'LOSS')
),

-- Forma recente: últimos cinco jogos cronológicos de cada equipe
match_form AS (
    SELECT
        *,

        COUNT(*) OVER (
            PARTITION BY tournament_id, season_id, team_id
            ORDER BY match_date, match_id
            ROWS BETWEEN 4 PRECEDING AND CURRENT ROW
        ) AS last_5_matches,

        SUM(points) OVER (
            PARTITION BY tournament_id, season_id, team_id
            ORDER BY match_date, match_id
            ROWS BETWEEN 4 PRECEDING AND CURRENT ROW
        ) AS last_5_points,

        COUNT(*) FILTER (
            WHERE result_normal_time = 'WIN'
        ) OVER (
            PARTITION BY tournament_id, season_id, team_id
            ORDER BY match_date, match_id
            ROWS BETWEEN 4 PRECEDING AND CURRENT ROW
        ) AS last_5_wins,

        COUNT(*) FILTER (
            WHERE result_normal_time = 'DRAW'
        ) OVER (
            PARTITION BY tournament_id, season_id, team_id
            ORDER BY match_date, match_id
            ROWS BETWEEN 4 PRECEDING AND CURRENT ROW
        ) AS last_5_draws,

        COUNT(*) FILTER (
            WHERE result_normal_time = 'LOSS'
        ) OVER (
            PARTITION BY tournament_id, season_id, team_id
            ORDER BY match_date, match_id
            ROWS BETWEEN 4 PRECEDING AND CURRENT ROW
        ) AS last_5_losses,

        SUM(goals_scored) OVER (
            PARTITION BY tournament_id, season_id, team_id
            ORDER BY match_date, match_id
            ROWS BETWEEN 4 PRECEDING AND CURRENT ROW
        ) AS last_5_goals_scored,

        SUM(goals_conceded) OVER (
            PARTITION BY tournament_id, season_id, team_id
            ORDER BY match_date, match_id
            ROWS BETWEEN 4 PRECEDING AND CURRENT ROW
        ) AS last_5_goals_conceded

    FROM season_matches
),

-- Agregação das partidas por equipe e rodada
round_aggregation AS (
    SELECT
        tournament_id,
        tournament_name,
        season_id,
        season_name,
        team_id,
        team_name,
        round,

        MIN(match_date) AS round_start_date,
        MAX(match_date) AS round_end_date,

        COUNT(*) AS round_matches,

        COUNT(*) FILTER (
            WHERE result_normal_time = 'WIN'
        ) AS round_wins,

        COUNT(*) FILTER (
            WHERE result_normal_time = 'DRAW'
        ) AS round_draws,

        COUNT(*) FILTER (
            WHERE result_normal_time = 'LOSS'
        ) AS round_losses,

        SUM(points) AS round_points,

        SUM(goals_scored) AS round_goals_scored,
        SUM(goals_conceded) AS round_goals_conceded,

        SUM(goals_scored) - SUM(goals_conceded)
            AS round_goal_difference,

        COUNT(*) FILTER (
            WHERE goals_conceded = 0
        ) AS round_clean_sheets,

        COUNT(*) FILTER (
            WHERE goals_scored = 0
        ) AS round_failed_to_score,

        COUNT(*) FILTER (
            WHERE goals_scored > 0
        ) AS round_matches_scored,

        COUNT(*) FILTER (
            WHERE goals_conceded > 0
        ) AS round_matches_conceded,

        -- Desempenho como mandante
        COUNT(*) FILTER (
            WHERE venue = 'HOME'
        ) AS round_home_matches,

        COUNT(*) FILTER (
            WHERE venue = 'HOME'
              AND result_normal_time = 'WIN'
        ) AS round_home_wins,

        COUNT(*) FILTER (
            WHERE venue = 'HOME'
              AND result_normal_time = 'DRAW'
        ) AS round_home_draws,

        COUNT(*) FILTER (
            WHERE venue = 'HOME'
              AND result_normal_time = 'LOSS'
        ) AS round_home_losses,

        SUM(points) FILTER (
            WHERE venue = 'HOME'
        ) AS round_home_points,

        SUM(goals_scored) FILTER (
            WHERE venue = 'HOME'
        ) AS round_home_goals_scored,

        SUM(goals_conceded) FILTER (
            WHERE venue = 'HOME'
        ) AS round_home_goals_conceded,

        -- Desempenho como visitante
        COUNT(*) FILTER (
            WHERE venue = 'AWAY'
        ) AS round_away_matches,

        COUNT(*) FILTER (
            WHERE venue = 'AWAY'
              AND result_normal_time = 'WIN'
        ) AS round_away_wins,

        COUNT(*) FILTER (
            WHERE venue = 'AWAY'
              AND result_normal_time = 'DRAW'
        ) AS round_away_draws,

        COUNT(*) FILTER (
            WHERE venue = 'AWAY'
              AND result_normal_time = 'LOSS'
        ) AS round_away_losses,

        SUM(points) FILTER (
            WHERE venue = 'AWAY'
        ) AS round_away_points,

        SUM(goals_scored) FILTER (
            WHERE venue = 'AWAY'
        ) AS round_away_goals_scored,

        SUM(goals_conceded) FILTER (
            WHERE venue = 'AWAY'
        ) AS round_away_goals_conceded

    FROM match_form
    WHERE round IS NOT NULL
      AND round > 0

    GROUP BY
        tournament_id,
        tournament_name,
        season_id,
        season_name,
        team_id,
        team_name,
        round
),

-- Identifica a última partida cronológica de cada equipe em cada rodada
last_match_ranked AS (
    SELECT
        tournament_id,
        season_id,
        team_id,
        round,
        last_5_matches,
        last_5_points,
        last_5_wins,
        last_5_draws,
        last_5_losses,
        last_5_goals_scored,
        last_5_goals_conceded,

        ROW_NUMBER() OVER (
            PARTITION BY
                tournament_id,
                season_id,
                team_id,
                round
            ORDER BY
                match_date DESC,
                match_id DESC
        ) AS row_num

    FROM match_form
    WHERE round IS NOT NULL
      AND round > 0
),

-- Junta os indicadores da rodada com a forma recente
round_data AS (
    SELECT
        r.*,

        f.last_5_matches,
        f.last_5_points,
        f.last_5_wins,
        f.last_5_draws,
        f.last_5_losses,
        f.last_5_goals_scored,
        f.last_5_goals_conceded,

        f.last_5_goals_scored
            - f.last_5_goals_conceded AS last_5_goal_difference

    FROM round_aggregation AS r

    LEFT JOIN last_match_ranked AS f
        ON r.tournament_id = f.tournament_id
       AND r.season_id = f.season_id
       AND r.team_id = f.team_id
       AND r.round = f.round
       AND f.row_num = 1
),

-- Acumulados por equipe e temporada
cumulative AS (
    SELECT
        *,

        SUM(round_matches) OVER w AS cumulative_matches,

        SUM(round_wins) OVER w AS cumulative_wins,
        SUM(round_draws) OVER w AS cumulative_draws,
        SUM(round_losses) OVER w AS cumulative_losses,

        SUM(round_points) OVER w AS cumulative_points,

        SUM(round_goals_scored) OVER w
            AS cumulative_goals_scored,

        SUM(round_goals_conceded) OVER w
            AS cumulative_goals_conceded,

        SUM(round_goal_difference) OVER w
            AS cumulative_goal_difference,

        SUM(round_clean_sheets) OVER w
            AS cumulative_clean_sheets,

        SUM(round_failed_to_score) OVER w
            AS cumulative_failed_to_score,

        SUM(round_matches_scored) OVER w
            AS cumulative_matches_scored,

        SUM(round_matches_conceded) OVER w
            AS cumulative_matches_conceded,

        -- Acumulado em casa
        SUM(round_home_matches) OVER w
            AS cumulative_home_matches,

        SUM(round_home_wins) OVER w
            AS cumulative_home_wins,

        SUM(round_home_draws) OVER w
            AS cumulative_home_draws,

        SUM(round_home_losses) OVER w
            AS cumulative_home_losses,

        SUM(round_home_points) OVER w
            AS cumulative_home_points,

        SUM(round_home_goals_scored) OVER w
            AS cumulative_home_goals_scored,

        SUM(round_home_goals_conceded) OVER w
            AS cumulative_home_goals_conceded,

        -- Acumulado fora
        SUM(round_away_matches) OVER w
            AS cumulative_away_matches,

        SUM(round_away_wins) OVER w
            AS cumulative_away_wins,

        SUM(round_away_draws) OVER w
            AS cumulative_away_draws,

        SUM(round_away_losses) OVER w
            AS cumulative_away_losses,

        SUM(round_away_points) OVER w
            AS cumulative_away_points,

        SUM(round_away_goals_scored) OVER w
            AS cumulative_away_goals_scored,

        SUM(round_away_goals_conceded) OVER w
            AS cumulative_away_goals_conceded

    FROM round_data

    WINDOW w AS (
        PARTITION BY tournament_id, season_id, team_id
        ORDER BY round
        ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
    )
)

SELECT
    *,

    -- Indicadores da rodada
    ROUND(
        100.0 * round_points
        / NULLIF(round_matches * 3, 0),
        2
    ) AS round_points_percentage,

    ROUND(
        1.0 * round_points
        / NULLIF(round_matches, 0),
        2
    ) AS round_points_per_match,

    ROUND(
        1.0 * round_goals_scored
        / NULLIF(round_matches, 0),
        2
    ) AS round_goals_scored_per_match,

    ROUND(
        1.0 * round_goals_conceded
        / NULLIF(round_matches, 0),
        2
    ) AS round_goals_conceded_per_match,

    ROUND(
        100.0 * round_matches_scored
        / NULLIF(round_matches, 0),
        2
    ) AS round_scoring_rate_pct,

    ROUND(
        100.0 * round_matches_conceded
        / NULLIF(round_matches, 0),
        2
    ) AS round_conceding_rate_pct,

    -- Indicadores acumulados
    ROUND(
        100.0 * cumulative_points
        / NULLIF(cumulative_matches * 3, 0),
        2
    ) AS cumulative_points_percentage,

    ROUND(
        1.0 * cumulative_points
        / NULLIF(cumulative_matches, 0),
        2
    ) AS cumulative_points_per_match,

    ROUND(
        1.0 * cumulative_goals_scored
        / NULLIF(cumulative_matches, 0),
        2
    ) AS cumulative_goals_scored_per_match,

    ROUND(
        1.0 * cumulative_goals_conceded
        / NULLIF(cumulative_matches, 0),
        2
    ) AS cumulative_goals_conceded_per_match,

    ROUND(
        100.0 * cumulative_matches_scored
        / NULLIF(cumulative_matches, 0),
        2
    ) AS cumulative_scoring_rate_pct,

    ROUND(
        100.0 * cumulative_matches_conceded
        / NULLIF(cumulative_matches, 0),
        2
    ) AS cumulative_conceding_rate_pct,

    -- Eficiência como mandante
    ROUND(
        100.0 * cumulative_home_points
        / NULLIF(cumulative_home_matches * 3, 0),
        2
    ) AS cumulative_home_points_percentage,

    ROUND(
        1.0 * cumulative_home_points
        / NULLIF(cumulative_home_matches, 0),
        2
    ) AS cumulative_home_points_per_match,

    ROUND(
        1.0 * cumulative_home_goals_scored
        / NULLIF(cumulative_home_matches, 0),
        2
    ) AS cumulative_home_goals_per_match,

    -- Eficiência como visitante
    ROUND(
        100.0 * cumulative_away_points
        / NULLIF(cumulative_away_matches * 3, 0),
        2
    ) AS cumulative_away_points_percentage,

    ROUND(
        1.0 * cumulative_away_points
        / NULLIF(cumulative_away_matches, 0),
        2
    ) AS cumulative_away_points_per_match,

    ROUND(
        1.0 * cumulative_away_goals_scored
        / NULLIF(cumulative_away_matches, 0),
        2
    ) AS cumulative_away_goals_per_match,

    -- Eficiência dos últimos cinco jogos
    ROUND(
        100.0 * last_5_points
        / NULLIF(last_5_matches * 3, 0),
        2
    ) AS last_5_points_percentage,

    ROUND(
        1.0 * last_5_points
        / NULLIF(last_5_matches, 0),
        2
    ) AS last_5_points_per_match

FROM cumulative;
