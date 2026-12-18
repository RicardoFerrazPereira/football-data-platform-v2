CREATE OR REPLACE VIEW main.vw_team_period_statistics AS

WITH team_matches AS (

    -- Perspectiva do mandante
    SELECT
        match_id,
        match_date,
        tournament_id,
        tournament_name,
        season_id,
        season_name,

        home_team_id AS team_id,
        home_team_name AS team_name,

        away_team_id AS opponent_team_id,
        away_team_name AS opponent_team_name,

        'home' AS team_side,
        'HOME' AS venue

    FROM main.matches

    UNION ALL

    -- Perspectiva do visitante
    SELECT
        match_id,
        match_date,
        tournament_id,
        tournament_name,
        season_id,
        season_name,

        away_team_id AS team_id,
        away_team_name AS team_name,

        home_team_id AS opponent_team_id,
        home_team_name AS opponent_team_name,

        'away' AS team_side,
        'AWAY' AS venue

    FROM main.matches
),

statistics_pivot AS (

    SELECT
        tm.match_id,
        tm.team_side,
        s.period,

        -- =====================================
        -- MATCH OVERVIEW
        -- =====================================

        MAX(CASE
            WHEN s.team_side = tm.team_side
             AND s.statistic_name = 'Ball possession'
            THEN s.value_numeric
        END) AS team_ball_possession,

        MAX(CASE
            WHEN s.team_side <> tm.team_side
             AND s.statistic_name = 'Ball possession'
            THEN s.value_numeric
        END) AS opponent_ball_possession,

        MAX(CASE
            WHEN s.team_side = tm.team_side
             AND s.statistic_name = 'Expected goals'
            THEN s.value_numeric
        END) AS team_expected_goals,

        MAX(CASE
            WHEN s.team_side <> tm.team_side
             AND s.statistic_name = 'Expected goals'
            THEN s.value_numeric
        END) AS opponent_expected_goals,

        MAX(CASE
            WHEN s.team_side = tm.team_side
             AND s.statistic_name = 'Big chances'
            THEN s.value_numeric
        END) AS team_big_chances,

        MAX(CASE
            WHEN s.team_side <> tm.team_side
             AND s.statistic_name = 'Big chances'
            THEN s.value_numeric
        END) AS opponent_big_chances,

        MAX(CASE
            WHEN s.team_side = tm.team_side
             AND s.statistic_name = 'Corner kicks'
            THEN s.value_numeric
        END) AS team_corner_kicks,

        MAX(CASE
            WHEN s.team_side <> tm.team_side
             AND s.statistic_name = 'Corner kicks'
            THEN s.value_numeric
        END) AS opponent_corner_kicks,

        MAX(CASE
            WHEN s.team_side = tm.team_side
             AND s.group_name = 'Match overview'
             AND s.statistic_name = 'Total shots'
            THEN s.value_numeric
        END) AS team_total_shots,

        MAX(CASE
            WHEN s.team_side <> tm.team_side
             AND s.group_name = 'Match overview'
             AND s.statistic_name = 'Total shots'
            THEN s.value_numeric
        END) AS opponent_total_shots,

        MAX(CASE
            WHEN s.team_side = tm.team_side
             AND s.statistic_name = 'Passes'
            THEN s.value_numeric
        END) AS team_passes,

        MAX(CASE
            WHEN s.team_side <> tm.team_side
             AND s.statistic_name = 'Passes'
            THEN s.value_numeric
        END) AS opponent_passes,

        MAX(CASE
            WHEN s.team_side = tm.team_side
             AND s.statistic_name = 'Fouls'
            THEN s.value_numeric
        END) AS team_fouls,

        MAX(CASE
            WHEN s.team_side <> tm.team_side
             AND s.statistic_name = 'Fouls'
            THEN s.value_numeric
        END) AS opponent_fouls,

        MAX(CASE
            WHEN s.team_side = tm.team_side
             AND s.statistic_name = 'Yellow cards'
            THEN s.value_numeric
        END) AS team_yellow_cards,

        MAX(CASE
            WHEN s.team_side <> tm.team_side
             AND s.statistic_name = 'Yellow cards'
            THEN s.value_numeric
        END) AS opponent_yellow_cards,

        MAX(CASE
            WHEN s.team_side = tm.team_side
             AND s.statistic_name = 'Red cards'
            THEN s.value_numeric
        END) AS team_red_cards,

        MAX(CASE
            WHEN s.team_side <> tm.team_side
             AND s.statistic_name = 'Red cards'
            THEN s.value_numeric
        END) AS opponent_red_cards,

        -- =====================================
        -- SHOTS
        -- =====================================

        MAX(CASE
            WHEN s.team_side = tm.team_side
             AND s.statistic_name = 'Shots on target'
            THEN s.value_numeric
        END) AS team_shots_on_target,

        MAX(CASE
            WHEN s.team_side <> tm.team_side
             AND s.statistic_name = 'Shots on target'
            THEN s.value_numeric
        END) AS opponent_shots_on_target,

        MAX(CASE
            WHEN s.team_side = tm.team_side
             AND s.statistic_name = 'Shots off target'
            THEN s.value_numeric
        END) AS team_shots_off_target,

        MAX(CASE
            WHEN s.team_side <> tm.team_side
             AND s.statistic_name = 'Shots off target'
            THEN s.value_numeric
        END) AS opponent_shots_off_target,

        MAX(CASE
            WHEN s.team_side = tm.team_side
             AND s.statistic_name = 'Blocked shots'
            THEN s.value_numeric
        END) AS team_blocked_shots,

        MAX(CASE
            WHEN s.team_side <> tm.team_side
             AND s.statistic_name = 'Blocked shots'
            THEN s.value_numeric
        END) AS opponent_blocked_shots,

        MAX(CASE
            WHEN s.team_side = tm.team_side
             AND s.statistic_name = 'Shots inside box'
            THEN s.value_numeric
        END) AS team_shots_inside_box,

        MAX(CASE
            WHEN s.team_side <> tm.team_side
             AND s.statistic_name = 'Shots inside box'
            THEN s.value_numeric
        END) AS opponent_shots_inside_box,

        MAX(CASE
            WHEN s.team_side = tm.team_side
             AND s.statistic_name = 'Shots outside box'
            THEN s.value_numeric
        END) AS team_shots_outside_box,

        MAX(CASE
            WHEN s.team_side <> tm.team_side
             AND s.statistic_name = 'Shots outside box'
            THEN s.value_numeric
        END) AS opponent_shots_outside_box,

        MAX(CASE
            WHEN s.team_side = tm.team_side
             AND s.statistic_name = 'Expected goals on target'
            THEN s.value_numeric
        END) AS team_expected_goals_on_target,

        MAX(CASE
            WHEN s.team_side <> tm.team_side
             AND s.statistic_name = 'Expected goals on target'
            THEN s.value_numeric
        END) AS opponent_expected_goals_on_target,

        -- =====================================
        -- DEFENDING
        -- =====================================

        MAX(CASE
            WHEN s.team_side = tm.team_side
             AND s.statistic_name = 'Tackles'
            THEN s.value_numeric
        END) AS team_total_tackles,

        MAX(CASE
            WHEN s.team_side <> tm.team_side
             AND s.statistic_name = 'Tackles'
            THEN s.value_numeric
        END) AS opponent_total_tackles,

        MAX(CASE
            WHEN s.team_side = tm.team_side
             AND s.statistic_name = 'Interceptions'
            THEN s.value_numeric
        END) AS team_interceptions,

        MAX(CASE
            WHEN s.team_side <> tm.team_side
             AND s.statistic_name = 'Interceptions'
            THEN s.value_numeric
        END) AS opponent_interceptions,

        MAX(CASE
            WHEN s.team_side = tm.team_side
             AND s.statistic_name = 'Recoveries'
            THEN s.value_numeric
        END) AS team_recoveries,

        MAX(CASE
            WHEN s.team_side <> tm.team_side
             AND s.statistic_name = 'Recoveries'
            THEN s.value_numeric
        END) AS opponent_recoveries,

        MAX(CASE
            WHEN s.team_side = tm.team_side
             AND s.statistic_name = 'Clearances'
            THEN s.value_numeric
        END) AS team_clearances,

        MAX(CASE
            WHEN s.team_side <> tm.team_side
             AND s.statistic_name = 'Clearances'
            THEN s.value_numeric
        END) AS opponent_clearances

    FROM main.statistics s

    INNER JOIN team_matches tm
        ON s.match_id = tm.match_id

    WHERE s.period IN ('1ST', '2ND')

    GROUP BY
        tm.match_id,
        tm.team_side,
        s.period
)

SELECT
    tm.match_id,
    tm.match_date,
    tm.tournament_id,
    tm.tournament_name,
    tm.season_id,
    tm.season_name,

    tm.team_id,
    tm.team_name,
    tm.opponent_team_id,
    tm.opponent_team_name,

    tm.team_side,
    tm.venue,

    sp.period,

    -- MATCH OVERVIEW
    sp.team_ball_possession,
    sp.opponent_ball_possession,
    sp.team_expected_goals,
    sp.opponent_expected_goals,
    sp.team_big_chances,
    sp.opponent_big_chances,
    sp.team_corner_kicks,
    sp.opponent_corner_kicks,
    sp.team_total_shots,
    sp.opponent_total_shots,
    sp.team_passes,
    sp.opponent_passes,
    sp.team_fouls,
    sp.opponent_fouls,
    sp.team_yellow_cards,
    sp.opponent_yellow_cards,
    sp.team_red_cards,
    sp.opponent_red_cards,

    -- SHOTS
    sp.team_shots_on_target,
    sp.opponent_shots_on_target,
    sp.team_shots_off_target,
    sp.opponent_shots_off_target,
    sp.team_blocked_shots,
    sp.opponent_blocked_shots,
    sp.team_shots_inside_box,
    sp.opponent_shots_inside_box,
    sp.team_shots_outside_box,
    sp.opponent_shots_outside_box,
    sp.team_expected_goals_on_target,
    sp.opponent_expected_goals_on_target,

    -- DEFENDING
    sp.team_total_tackles,
    sp.opponent_total_tackles,
    sp.team_interceptions,
    sp.opponent_interceptions,
    sp.team_recoveries,
    sp.opponent_recoveries,
    sp.team_clearances,
    sp.opponent_clearances

FROM team_matches tm

INNER JOIN statistics_pivot sp
    ON tm.match_id = sp.match_id
    AND tm.team_side = sp.team_side;