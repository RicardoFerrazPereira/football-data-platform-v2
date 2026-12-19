
CREATE OR REPLACE VIEW main.vw_team_statistics AS

WITH match_base AS (
    SELECT
        match_id,
        match_date,
        tournament_id,
        tournament_name,
        season_id,
        season_name,
        home_team_id,
        home_team_name,
        away_team_id,
        away_team_name
    FROM main.matches
),

statistics_pivot AS (
    SELECT
        s.match_id,

        -- MATCH OVERVIEW
        MAX(CASE WHEN s.team_side = 'home' AND s.statistic_name = 'Ball possession'
            THEN s.value_numeric END) AS home_ball_possession,
        MAX(CASE WHEN s.team_side = 'away' AND s.statistic_name = 'Ball possession'
            THEN s.value_numeric END) AS away_ball_possession,

        MAX(CASE WHEN s.team_side = 'home' AND s.statistic_name = 'Expected goals'
            AND s.group_name = 'Match overview'
            THEN s.value_numeric END) AS home_expected_goals,
        MAX(CASE WHEN s.team_side = 'away' AND s.statistic_name = 'Expected goals'
            AND s.group_name = 'Match overview'
            THEN s.value_numeric END) AS away_expected_goals,

        MAX(CASE WHEN s.team_side = 'home' AND s.statistic_name = 'Big chances'
            THEN s.value_numeric END) AS home_big_chances,
        MAX(CASE WHEN s.team_side = 'away' AND s.statistic_name = 'Big chances'
            THEN s.value_numeric END) AS away_big_chances,

        MAX(CASE WHEN s.team_side = 'home' AND s.statistic_name = 'Corner kicks'
            THEN s.value_numeric END) AS home_corner_kicks,
        MAX(CASE WHEN s.team_side = 'away' AND s.statistic_name = 'Corner kicks'
            THEN s.value_numeric END) AS away_corner_kicks,

        MAX(CASE WHEN s.team_side = 'home' AND s.statistic_name = 'Total shots'
            AND s.group_name = 'Match overview'
            THEN s.value_numeric END) AS home_total_shots,
        MAX(CASE WHEN s.team_side = 'away' AND s.statistic_name = 'Total shots'
            AND s.group_name = 'Match overview'
            THEN s.value_numeric END) AS away_total_shots,

        MAX(CASE WHEN s.team_side = 'home' AND s.statistic_name = 'Passes'
            THEN s.value_numeric END) AS home_passes,
        MAX(CASE WHEN s.team_side = 'away' AND s.statistic_name = 'Passes'
            THEN s.value_numeric END) AS away_passes,

        MAX(CASE WHEN s.team_side = 'home' AND s.statistic_name = 'Fouls'
            THEN s.value_numeric END) AS home_fouls,
        MAX(CASE WHEN s.team_side = 'away' AND s.statistic_name = 'Fouls'
            THEN s.value_numeric END) AS away_fouls,

        MAX(CASE WHEN s.team_side = 'home' AND s.statistic_name = 'Yellow cards'
            THEN s.value_numeric END) AS home_yellow_cards,
        MAX(CASE WHEN s.team_side = 'away' AND s.statistic_name = 'Yellow cards'
            THEN s.value_numeric END) AS away_yellow_cards,

        MAX(CASE WHEN s.team_side = 'home' AND s.statistic_name = 'Red cards'
            THEN s.value_numeric END) AS home_red_cards,
        MAX(CASE WHEN s.team_side = 'away' AND s.statistic_name = 'Red cards'
            THEN s.value_numeric END) AS away_red_cards,

        MAX(CASE WHEN s.team_side = 'home' AND s.statistic_name = 'Average rating'
            THEN s.value_numeric END) AS home_average_rating,
        MAX(CASE WHEN s.team_side = 'away' AND s.statistic_name = 'Average rating'
            THEN s.value_numeric END) AS away_average_rating,

        -- SHOTS
        MAX(CASE WHEN s.team_side = 'home' AND s.statistic_name = 'Shots on target'
            THEN s.value_numeric END) AS home_shots_on_target,
        MAX(CASE WHEN s.team_side = 'away' AND s.statistic_name = 'Shots on target'
            THEN s.value_numeric END) AS away_shots_on_target,

        MAX(CASE WHEN s.team_side = 'home' AND s.statistic_name = 'Shots off target'
            THEN s.value_numeric END) AS home_shots_off_target,
        MAX(CASE WHEN s.team_side = 'away' AND s.statistic_name = 'Shots off target'
            THEN s.value_numeric END) AS away_shots_off_target,

        MAX(CASE WHEN s.team_side = 'home' AND s.statistic_name = 'Blocked shots'
            THEN s.value_numeric END) AS home_blocked_shots,
        MAX(CASE WHEN s.team_side = 'away' AND s.statistic_name = 'Blocked shots'
            THEN s.value_numeric END) AS away_blocked_shots,

        MAX(CASE WHEN s.team_side = 'home' AND s.statistic_name = 'Shots inside box'
            THEN s.value_numeric END) AS home_shots_inside_box,
        MAX(CASE WHEN s.team_side = 'away' AND s.statistic_name = 'Shots inside box'
            THEN s.value_numeric END) AS away_shots_inside_box,

        MAX(CASE WHEN s.team_side = 'home' AND s.statistic_name = 'Shots outside box'
            THEN s.value_numeric END) AS home_shots_outside_box,
        MAX(CASE WHEN s.team_side = 'away' AND s.statistic_name = 'Shots outside box'
            THEN s.value_numeric END) AS away_shots_outside_box,

        MAX(CASE WHEN s.team_side = 'home' AND s.statistic_name = 'Expected goals on target'
            THEN s.value_numeric END) AS home_expected_goals_on_target,
        MAX(CASE WHEN s.team_side = 'away' AND s.statistic_name = 'Expected goals on target'
            THEN s.value_numeric END) AS away_expected_goals_on_target,

        MAX(CASE WHEN s.team_side = 'home' AND s.statistic_name = 'Hit woodwork'
            THEN s.value_numeric END) AS home_hit_woodwork,
        MAX(CASE WHEN s.team_side = 'away' AND s.statistic_name = 'Hit woodwork'
            THEN s.value_numeric END) AS away_hit_woodwork,

        -- PASSES
        MAX(CASE WHEN s.team_side = 'home' AND s.statistic_name = 'Accurate passes'
            THEN s.value_numeric END) AS home_accurate_passes,
        MAX(CASE WHEN s.team_side = 'away' AND s.statistic_name = 'Accurate passes'
            THEN s.value_numeric END) AS away_accurate_passes,

        MAX(CASE WHEN s.team_side = 'home' AND s.statistic_name = 'Final third entries'
            THEN s.value_numeric END) AS home_final_third_entries,
        MAX(CASE WHEN s.team_side = 'away' AND s.statistic_name = 'Final third entries'
            THEN s.value_numeric END) AS away_final_third_entries,

        MAX(CASE WHEN s.team_side = 'home' AND s.statistic_name = 'Crosses'
            THEN s.value_numeric END) AS home_crosses,
        MAX(CASE WHEN s.team_side = 'away' AND s.statistic_name = 'Crosses'
            THEN s.value_numeric END) AS away_crosses,

        MAX(CASE WHEN s.team_side = 'home' AND s.statistic_name = 'Long balls'
            THEN s.value_numeric END) AS home_long_balls,
        MAX(CASE WHEN s.team_side = 'away' AND s.statistic_name = 'Long balls'
            THEN s.value_numeric END) AS away_long_balls,

        -- DEFENDING
        MAX(CASE WHEN s.team_side = 'home' AND s.statistic_name = 'Total tackles'
            THEN s.value_numeric END) AS home_total_tackles,
        MAX(CASE WHEN s.team_side = 'away' AND s.statistic_name = 'Total tackles'
            THEN s.value_numeric END) AS away_total_tackles,

        MAX(CASE WHEN s.team_side = 'home' AND s.statistic_name = 'Tackles won'
            THEN s.value_numeric END) AS home_tackles_won_pct,
        MAX(CASE WHEN s.team_side = 'away' AND s.statistic_name = 'Tackles won'
            THEN s.value_numeric END) AS away_tackles_won_pct,

        MAX(CASE WHEN s.team_side = 'home' AND s.statistic_name = 'Interceptions'
            THEN s.value_numeric END) AS home_interceptions,
        MAX(CASE WHEN s.team_side = 'away' AND s.statistic_name = 'Interceptions'
            THEN s.value_numeric END) AS away_interceptions,

        MAX(CASE WHEN s.team_side = 'home' AND s.statistic_name = 'Recoveries'
            THEN s.value_numeric END) AS home_recoveries,
        MAX(CASE WHEN s.team_side = 'away' AND s.statistic_name = 'Recoveries'
            THEN s.value_numeric END) AS away_recoveries,

        MAX(CASE WHEN s.team_side = 'home' AND s.statistic_name = 'Clearances'
            THEN s.value_numeric END) AS home_clearances,
        MAX(CASE WHEN s.team_side = 'away' AND s.statistic_name = 'Clearances'
            THEN s.value_numeric END) AS away_clearances,

        -- DUELS
        MAX(CASE WHEN s.team_side = 'home' AND s.statistic_name = 'Duels'
            THEN s.value_numeric END) AS home_duels_pct,
        MAX(CASE WHEN s.team_side = 'away' AND s.statistic_name = 'Duels'
            THEN s.value_numeric END) AS away_duels_pct,

        MAX(CASE WHEN s.team_side = 'home' AND s.statistic_name = 'Dispossessed'
            THEN s.value_numeric END) AS home_dispossessed,
        MAX(CASE WHEN s.team_side = 'away' AND s.statistic_name = 'Dispossessed'
            THEN s.value_numeric END) AS away_dispossessed

    FROM main.statistics s
    WHERE s.period = 'ALL'
      AND s.team_side IN ('home', 'away')
    GROUP BY s.match_id
)

SELECT
    mb.*,
    sp.* EXCLUDE (match_id)
FROM match_base mb
LEFT JOIN statistics_pivot sp
    ON mb.match_id = sp.match_id;
