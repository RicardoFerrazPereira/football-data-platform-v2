
CREATE OR REPLACE VIEW main.vw_team_match AS

SELECT
    match_id,
    match_date,
    tournament_id,
    tournament_name,
    season_id,
    season_name,
    status,

    home_team_id AS team_id,
    home_team_name AS team_name,

    away_team_id AS opponent_team_id,
    away_team_name AS opponent_team_name,

    'HOME' AS venue,

    home_score AS goals_scored,
    away_score AS goals_conceded,

    home_score_penalties AS penalties_scored,
    away_score_penalties AS penalties_conceded,

    home_result_normal_time AS result_normal_time,
    home_result_final AS result_final,

    CASE
        WHEN home_result_normal_time = 'WIN' THEN 3
        WHEN home_result_normal_time = 'DRAW' THEN 1
        WHEN home_result_normal_time = 'LOSS' THEN 0
        ELSE NULL
    END AS points

FROM main.vw_matches

UNION ALL

SELECT
    match_id,
    match_date,
    tournament_id,
    tournament_name,
    season_id,
    season_name,
    status,

    away_team_id AS team_id,
    away_team_name AS team_name,

    home_team_id AS opponent_team_id,
    home_team_name AS opponent_team_name,

    'AWAY' AS venue,

    away_score AS goals_scored,
    home_score AS goals_conceded,

    away_score_penalties AS penalties_scored,
    home_score_penalties AS penalties_conceded,

    away_result_normal_time AS result_normal_time,
    away_result_final AS result_final,

    CASE
        WHEN away_result_normal_time = 'WIN' THEN 3
        WHEN away_result_normal_time = 'DRAW' THEN 1
        WHEN away_result_normal_time = 'LOSS' THEN 0
        ELSE NULL
    END AS points

FROM main.vw_matches;
