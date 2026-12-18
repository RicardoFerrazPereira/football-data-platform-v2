
CREATE OR REPLACE VIEW main.vw_team_season_metrics AS

WITH team_match_stats AS (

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
        tm.status,
        tm.result_normal_time,
        tm.result_final,
        tm.points,
        tm.goals_scored,
        tm.goals_conceded,

        CASE WHEN tm.venue = 'HOME'
            THEN ts.home_ball_possession
            ELSE ts.away_ball_possession
        END AS ball_possession,

        CASE WHEN tm.venue = 'HOME'
            THEN ts.home_expected_goals
            ELSE ts.away_expected_goals
        END AS expected_goals,

        CASE WHEN tm.venue = 'HOME'
            THEN ts.home_big_chances
            ELSE ts.away_big_chances
        END AS big_chances,

        CASE WHEN tm.venue = 'HOME'
            THEN ts.home_corner_kicks
            ELSE ts.away_corner_kicks
        END AS corner_kicks,

        CASE WHEN tm.venue = 'HOME'
            THEN ts.home_total_shots
            ELSE ts.away_total_shots
        END AS total_shots,

        CASE WHEN tm.venue = 'HOME'
            THEN ts.home_shots_on_target
            ELSE ts.away_shots_on_target
        END AS shots_on_target,

        CASE WHEN tm.venue = 'HOME'
            THEN ts.home_shots_off_target
            ELSE ts.away_shots_off_target
        END AS shots_off_target,

        CASE WHEN tm.venue = 'HOME'
            THEN ts.home_blocked_shots
            ELSE ts.away_blocked_shots
        END AS blocked_shots,

        CASE WHEN tm.venue = 'HOME'
            THEN ts.home_shots_inside_box
            ELSE ts.away_shots_inside_box
        END AS shots_inside_box,

        CASE WHEN tm.venue = 'HOME'
            THEN ts.home_shots_outside_box
            ELSE ts.away_shots_outside_box
        END AS shots_outside_box,

        CASE WHEN tm.venue = 'HOME'
            THEN ts.home_expected_goals_on_target
            ELSE ts.away_expected_goals_on_target
        END AS expected_goals_on_target,

        CASE WHEN tm.venue = 'HOME'
            THEN ts.home_passes
            ELSE ts.away_passes
        END AS passes,

        CASE WHEN tm.venue = 'HOME'
            THEN ts.home_accurate_passes
            ELSE ts.away_accurate_passes
        END AS accurate_passes,

        CASE WHEN tm.venue = 'HOME'
            THEN ts.home_final_third_entries
            ELSE ts.away_final_third_entries
        END AS final_third_entries,

        CASE WHEN tm.venue = 'HOME'
            THEN ts.home_crosses
            ELSE ts.away_crosses
        END AS crosses,

        CASE WHEN tm.venue = 'HOME'
            THEN ts.home_long_balls
            ELSE ts.away_long_balls
        END AS long_balls,

        CASE WHEN tm.venue = 'HOME'
            THEN ts.home_fouls
            ELSE ts.away_fouls
        END AS fouls,

        CASE WHEN tm.venue = 'HOME'
            THEN ts.home_yellow_cards
            ELSE ts.away_yellow_cards
        END AS yellow_cards,

        CASE WHEN tm.venue = 'HOME'
            THEN ts.home_red_cards
            ELSE ts.away_red_cards
        END AS red_cards,

        CASE WHEN tm.venue = 'HOME'
            THEN ts.home_total_tackles
            ELSE ts.away_total_tackles
        END AS total_tackles,

        CASE WHEN tm.venue = 'HOME'
            THEN ts.home_tackles_won_pct
            ELSE ts.away_tackles_won_pct
        END AS tackles_won_pct,

        CASE WHEN tm.venue = 'HOME'
            THEN ts.home_interceptions
            ELSE ts.away_interceptions
        END AS interceptions,

        CASE WHEN tm.venue = 'HOME'
            THEN ts.home_recoveries
            ELSE ts.away_recoveries
        END AS recoveries,

        CASE WHEN tm.venue = 'HOME'
            THEN ts.home_clearances
            ELSE ts.away_clearances
        END AS clearances,

        CASE WHEN tm.venue = 'HOME'
            THEN ts.home_duels_pct
            ELSE ts.away_duels_pct
        END AS duels_pct,

        CASE WHEN tm.venue = 'HOME'
            THEN ts.home_dispossessed
            ELSE ts.away_dispossessed
        END AS dispossessed,

        CASE WHEN tm.venue = 'HOME'
            THEN ts.home_hit_woodwork
            ELSE ts.away_hit_woodwork
        END AS hit_woodwork,

        CASE WHEN tm.venue = 'HOME'
            THEN ts.home_average_rating
            ELSE ts.away_average_rating
        END AS average_rating

    FROM main.vw_team_match tm

    LEFT JOIN main.vw_team_statistics ts
        ON tm.match_id = ts.match_id

    WHERE LOWER(tm.status) = 'finished'
)

SELECT

    team_id,
    team_name,
    tournament_id,
    tournament_name,
    season_id,
    season_name,

    COUNT(*) AS matches_finished,

    COUNT(*) FILTER (
        WHERE result_normal_time IN ('WIN', 'DRAW', 'LOSS')
    ) AS matches_played,

    COUNT(*) FILTER (
        WHERE result_normal_time = 'WIN'
    ) AS wins,

    COUNT(*) FILTER (
        WHERE result_normal_time = 'DRAW'
    ) AS draws,

    COUNT(*) FILTER (
        WHERE result_normal_time = 'LOSS'
    ) AS losses,

    SUM(points) AS points,

    ROUND(
        100.0 * SUM(points) FILTER (
            WHERE result_normal_time IN ('WIN', 'DRAW', 'LOSS')
        )
        / NULLIF(
            COUNT(*) FILTER (
                WHERE result_normal_time IN ('WIN', 'DRAW', 'LOSS')
            ) * 3,
            0
        ),
        2
    ) AS points_percentage,

    SUM(goals_scored) AS goals_scored,
    SUM(goals_conceded) AS goals_conceded,

    SUM(goals_scored) - SUM(goals_conceded)
        AS goal_difference,

    ROUND(AVG(goals_scored), 2)
        AS goals_scored_per_match,

    ROUND(AVG(goals_conceded), 2)
        AS goals_conceded_per_match,

    COUNT(*) FILTER (
        WHERE expected_goals IS NOT NULL
           OR ball_possession IS NOT NULL
           OR total_shots IS NOT NULL
           OR passes IS NOT NULL
    ) AS matches_with_statistics,

    COUNT(expected_goals) AS matches_with_xg,
    COUNT(ball_possession) AS matches_with_possession,
    COUNT(total_shots) AS matches_with_shots,
    COUNT(passes) AS matches_with_passes,

    SUM(expected_goals) AS expected_goals_total,
    ROUND(AVG(expected_goals), 2)
        AS expected_goals_per_match,

    SUM(big_chances) AS big_chances,
    SUM(corner_kicks) AS corner_kicks,
    SUM(total_shots) AS total_shots,
    SUM(shots_on_target) AS shots_on_target,
    SUM(shots_off_target) AS shots_off_target,
    SUM(blocked_shots) AS blocked_shots,
    SUM(shots_inside_box) AS shots_inside_box,
    SUM(shots_outside_box) AS shots_outside_box,
    SUM(expected_goals_on_target) AS expected_goals_on_target,
    SUM(hit_woodwork) AS hit_woodwork,

    ROUND(
        100.0 * SUM(
            CASE
                WHEN total_shots IS NOT NULL
                THEN goals_scored
            END
        ) / NULLIF(SUM(total_shots), 0),
        2
    ) AS shot_conversion_pct,

    ROUND(AVG(ball_possession), 2)
        AS avg_ball_possession,

    SUM(passes) AS passes,
    SUM(accurate_passes) AS accurate_passes,

    ROUND(
        100.0 * SUM(accurate_passes)
        / NULLIF(SUM(passes), 0),
        2
    ) AS pass_accuracy_pct,

    SUM(final_third_entries) AS final_third_entries,
    SUM(crosses) AS crosses,
    SUM(long_balls) AS long_balls,

    SUM(total_tackles) AS total_tackles,
    ROUND(AVG(tackles_won_pct), 2)
        AS avg_tackles_won_pct,

    SUM(interceptions) AS interceptions,
    SUM(recoveries) AS recoveries,
    SUM(clearances) AS clearances,

    ROUND(AVG(duels_pct), 2)
        AS avg_duels_pct,

    SUM(dispossessed) AS dispossessed,
    SUM(fouls) AS fouls,
    SUM(yellow_cards) AS yellow_cards,
    SUM(red_cards) AS red_cards,

    ROUND(AVG(average_rating), 2)
        AS avg_team_rating,

    -- COBERTURA: GOLS
    COUNT(goals_scored) AS matches_with_goals_scored,
    COUNT(goals_conceded) AS matches_with_goals_conceded,

    -- COBERTURA: ATAQUE
    COUNT(big_chances) AS matches_with_big_chances,
    COUNT(corner_kicks) AS matches_with_corners,

    -- COBERTURA: FINALIZACOES
    COUNT(shots_on_target) AS matches_with_shots_on_target,
    COUNT(shots_off_target) AS matches_with_shots_off_target,
    COUNT(blocked_shots) AS matches_with_blocked_shots,
    COUNT(shots_inside_box) AS matches_with_shots_inside_box,
    COUNT(shots_outside_box) AS matches_with_shots_outside_box,
    COUNT(expected_goals_on_target) AS matches_with_xgot,
    COUNT(hit_woodwork) AS matches_with_woodwork,

    -- COBERTURA: PASSES E POSSE
    COUNT(accurate_passes) AS matches_with_accurate_passes,
    COUNT(final_third_entries) AS matches_with_final_third_entries,
    COUNT(crosses) AS matches_with_crosses,
    COUNT(long_balls) AS matches_with_long_balls,

    -- COBERTURA: DEFESA
    COUNT(total_tackles) AS matches_with_tackles,
    COUNT(tackles_won_pct) AS matches_with_tackles_won_pct,
    COUNT(interceptions) AS matches_with_interceptions,
    COUNT(recoveries) AS matches_with_recoveries,
    COUNT(clearances) AS matches_with_clearances,
    COUNT(duels_pct) AS matches_with_duels_pct,
    COUNT(dispossessed) AS matches_with_dispossessed,

    -- COBERTURA: DISCIPLINA
    COUNT(fouls) AS matches_with_fouls,
    COUNT(yellow_cards) AS matches_with_yellow_cards,
    COUNT(red_cards) AS matches_with_red_cards,

    -- COBERTURA: AVALIACAO
    COUNT(average_rating) AS matches_with_team_rating

FROM team_match_stats

GROUP BY
    team_id,
    team_name,
    tournament_id,
    tournament_name,
    season_id,
    season_name;
