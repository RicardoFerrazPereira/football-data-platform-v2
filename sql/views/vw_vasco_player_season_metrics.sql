CREATE OR REPLACE VIEW main.vw_vasco_player_season_metrics AS

WITH position_totals AS (
    SELECT
        player_id, team_id, season_id, tournament_id, "position",
        SUM(COALESCE(minutes_played, 0)) AS position_minutes
    FROM main.vw_vasco_player_match_statistics_deep
    WHERE "position" IS NOT NULL
    GROUP BY player_id, team_id, season_id, tournament_id, "position"
),

dominant_position AS (
    SELECT player_id, team_id, season_id, tournament_id, "position"
    FROM (
        SELECT *,
            ROW_NUMBER() OVER (
                PARTITION BY player_id, team_id, season_id, tournament_id
                ORDER BY position_minutes DESC, "position" ASC
            ) AS position_rank
        FROM position_totals
    )
    WHERE position_rank = 1
),

aggregated_base AS (
    SELECT
        -- Identificação
        player_id,
        MAX(player_name)      AS player_name,
        team_id,
        season_id,
        MAX(season_name)      AS season_name,
        tournament_id,
        MAX(tournament_name)  AS tournament_name,

        -- Participação
        COUNT(DISTINCT CASE WHEN did_play THEN match_id END) AS matches_played,
        SUM(COALESCE(minutes_played, 0))                     AS minutes_played,

        -- Rating (média ponderada por minutos)
        SUM(CASE WHEN rating IS NOT NULL AND did_play THEN rating * minutes_played ELSE 0 END) AS rating_weighted_sum,
        SUM(CASE WHEN rating IS NOT NULL AND did_play THEN minutes_played             ELSE 0 END) AS rating_minutes,

        -- Performance geral
        SUM(touches)          AS touches,
        SUM(possession_lost)  AS possession_lost,

        -- Ataque
        SUM(goals)                    AS goals,
        SUM(assists)                  AS assists,
        SUM(own_goals)                AS own_goals,
        -- xG/xA/xGOT: métricas contínuas.
        -- Na view de partida, jogador que não entrou tem NULL (SUM ignora).
        -- Jogador que jogou tem valor (0.0 ou positivo), que é acumulado aqui.
        -- Os _per_game/_per_90 derivados usam matches_played/minutes_played corretamente.
        SUM(expected_goals)           AS expected_goals,
        SUM(expected_assists)         AS expected_assists,
        SUM(expected_goals_on_target) AS expected_goals_on_target,
        SUM(total_shots)              AS total_shots,
        SUM(shots_on_target)          AS shots_on_target,
        SUM(shots_off_target)         AS shots_off_target,
        SUM(hit_woodwork)             AS hit_woodwork,
        SUM(big_chances_created)      AS big_chances_created,
        SUM(big_chances_missed)       AS big_chances_missed,

        -- Passes
        SUM(total_passes)         AS total_passes,
        SUM(accurate_passes)      AS accurate_passes,
        SUM(key_passes)           AS key_passes,
        SUM(total_long_balls)     AS total_long_balls,
        SUM(accurate_long_balls)  AS accurate_long_balls,
        SUM(total_crosses)        AS total_crosses,
        SUM(accurate_crosses)     AS accurate_crosses,

        -- Passes por setor do campo  (NOVO)
        SUM(accurate_own_half_passes)         AS accurate_own_half_passes,
        SUM(total_own_half_passes)            AS total_own_half_passes,
        SUM(accurate_opposition_half_passes)  AS accurate_opposition_half_passes,
        SUM(total_opposition_half_passes)     AS total_opposition_half_passes,

        -- Defesa
        SUM(total_tackles)             AS total_tackles,
        SUM(tackles_won)               AS tackles_won,
        SUM(interceptions)             AS interceptions,
        SUM(total_clearances)          AS total_clearances,
        SUM(outfielder_blocks)         AS outfielder_blocks,
        SUM(blocked_scoring_attempts)  AS blocked_scoring_attempts,
        SUM(challenges_lost)           AS challenges_lost,
        SUM(last_man_tackles)          AS last_man_tackles,
        SUM(errors_leading_to_shot)    AS errors_leading_to_shot,
        SUM(errors_leading_to_goal)    AS errors_leading_to_goal,
        SUM(clearances_off_line)       AS clearances_off_line,

        -- Duelos
        SUM(duels_won)          AS duels_won,
        SUM(duels_lost)         AS duels_lost,
        SUM(aerial_duels_won)   AS aerial_duels_won,
        SUM(aerial_duels_lost)  AS aerial_duels_lost,
        SUM(total_contests)     AS total_contests,
        SUM(contests_won)       AS contests_won,

        -- Posse / recuperação
        SUM(ball_recoveries)        AS ball_recoveries,
        SUM(dispossessed)           AS dispossessed,
        SUM(unsuccessful_touches)   AS unsuccessful_touches,

        -- Condução / progressão
        SUM(ball_carries_count)                         AS ball_carries_count,
        SUM(total_ball_carries_distance)                AS total_ball_carries_distance,
        SUM(progressive_ball_carries_count)             AS progressive_ball_carries_count,
        SUM(total_progressive_ball_carries_distance)    AS total_progressive_ball_carries_distance,
        SUM(total_progression)                          AS total_progression,
        MAX(best_ball_carry_progression)                AS best_ball_carry_progression,

        -- Disciplina
        SUM(fouls)               AS fouls,
        SUM(was_fouled)          AS was_fouled,
        SUM(offsides)            AS offsides,
        SUM(penalties_conceded)  AS penalties_conceded,
        SUM(penalties_won)       AS penalties_won,
        SUM(penalties_missed)    AS penalties_missed,

        -- Disputa de pênaltis
        SUM(penalty_shootout_goals)   AS penalty_shootout_goals,
        SUM(penalty_shootout_misses)  AS penalty_shootout_misses,
        SUM(penalty_shootout_saves)   AS penalty_shootout_saves,

        -- Físico
        SUM(kilometers_covered)                     AS kilometers_covered,
        SUM(meters_covered_running_km)              AS meters_covered_running_km,
        SUM(meters_covered_high_speed_running_km)   AS meters_covered_high_speed_running_km,
        SUM(meters_covered_sprinting_km)            AS meters_covered_sprinting_km,
        SUM(number_of_sprints)                      AS number_of_sprints,
        MAX(top_speed)                              AS top_speed,

        -- Goleiro
        SUM(saves)                       AS saves,
        SUM(saved_shots_from_inside_box) AS saved_shots_from_inside_box,
        SUM(good_high_claims)            AS good_high_claims,
        SUM(punches)                     AS punches,
        SUM(crosses_not_claimed)         AS crosses_not_claimed,
        SUM(total_keeper_sweeper)        AS total_keeper_sweeper,
        SUM(accurate_keeper_sweeper)     AS accurate_keeper_sweeper,
        SUM(penalties_faced)             AS penalties_faced,
        SUM(penalty_saves)               AS penalty_saves,
        SUM(goals_conceded)              AS goals_conceded,       -- NOVO
        SUM(goals_prevented)             AS goals_prevented,      -- NOVO (métrica acumulada)
        SUM(keeper_save_value)           AS keeper_save_value     -- NOVO (ver nota)

    FROM main.vw_vasco_player_match_statistics_deep
    GROUP BY player_id, team_id, season_id, tournament_id
),

aggregated AS (
    SELECT ab.*, dp."position"
    FROM aggregated_base ab
    LEFT JOIN dominant_position dp
        USING (player_id, team_id, season_id, tournament_id)
),

metrics AS (
    SELECT
        -- Identificação
        player_id, player_name, team_id,
        season_id, season_name, tournament_id, tournament_name,
        "position",

        matches_played,
        minutes_played,

        -- Rating
        ROUND(rating_weighted_sum / NULLIF(rating_minutes, 0), 2) AS average_rating,

        -- Performance
        touches,
        ROUND(touches / NULLIF(matches_played, 0), 2)         AS touches_per_game,
        ROUND(touches * 90.0 / NULLIF(minutes_played, 0), 2)  AS touches_per_90,
        possession_lost,
        ROUND(possession_lost / NULLIF(matches_played, 0), 2)        AS possession_lost_per_game,
        ROUND(possession_lost * 90.0 / NULLIF(minutes_played, 0), 2) AS possession_lost_per_90,

        -- Ataque
        goals,
        ROUND(goals / NULLIF(matches_played, 0), 2)        AS goals_per_game,
        ROUND(goals * 90.0 / NULLIF(minutes_played, 0), 2) AS goals_per_90,
        assists,
        ROUND(assists / NULLIF(matches_played, 0), 2)        AS assists_per_game,
        ROUND(assists * 90.0 / NULLIF(minutes_played, 0), 2) AS assists_per_90,
        own_goals,
        ROUND(own_goals / NULLIF(matches_played, 0), 2)        AS own_goals_per_game,
        ROUND(own_goals * 90.0 / NULLIF(minutes_played, 0), 2) AS own_goals_per_90,
        expected_goals,
        ROUND(expected_goals / NULLIF(matches_played, 0), 3)        AS xg_per_game,
        ROUND(expected_goals * 90.0 / NULLIF(minutes_played, 0), 3) AS xg_per_90,
        expected_assists,
        ROUND(expected_assists / NULLIF(matches_played, 0), 3)        AS xa_per_game,
        ROUND(expected_assists * 90.0 / NULLIF(minutes_played, 0), 3) AS xa_per_90,
        expected_goals_on_target,
        ROUND(expected_goals_on_target / NULLIF(matches_played, 0), 3)        AS xgot_per_game,
        ROUND(expected_goals_on_target * 90.0 / NULLIF(minutes_played, 0), 3) AS xgot_per_90,
        total_shots,
        ROUND(total_shots / NULLIF(matches_played, 0), 2)        AS shots_per_game,
        ROUND(total_shots * 90.0 / NULLIF(minutes_played, 0), 2) AS shots_per_90,
        shots_on_target,
        ROUND(shots_on_target / NULLIF(matches_played, 0), 2)        AS shots_on_target_per_game,
        ROUND(shots_on_target * 90.0 / NULLIF(minutes_played, 0), 2) AS shots_on_target_per_90,
        shots_off_target,
        ROUND(shots_off_target / NULLIF(matches_played, 0), 2)        AS shots_off_target_per_game,
        ROUND(shots_off_target * 90.0 / NULLIF(minutes_played, 0), 2) AS shots_off_target_per_90,
        hit_woodwork,
        ROUND(hit_woodwork / NULLIF(matches_played, 0), 2)        AS hit_woodwork_per_game,
        ROUND(hit_woodwork * 90.0 / NULLIF(minutes_played, 0), 2) AS hit_woodwork_per_90,
        big_chances_created,
        ROUND(big_chances_created / NULLIF(matches_played, 0), 2)        AS big_chances_created_per_game,
        ROUND(big_chances_created * 90.0 / NULLIF(minutes_played, 0), 2) AS big_chances_created_per_90,
        big_chances_missed,
        ROUND(big_chances_missed / NULLIF(matches_played, 0), 2)        AS big_chances_missed_per_game,
        ROUND(big_chances_missed * 90.0 / NULLIF(minutes_played, 0), 2) AS big_chances_missed_per_90,
        ROUND(shots_on_target / NULLIF(total_shots, 0), 4) AS shot_accuracy,

        -- Passes
        total_passes,
        ROUND(total_passes / NULLIF(matches_played, 0), 2)        AS passes_per_game,
        ROUND(total_passes * 90.0 / NULLIF(minutes_played, 0), 2) AS passes_per_90,
        accurate_passes,
        ROUND(accurate_passes / NULLIF(matches_played, 0), 2)        AS accurate_passes_per_game,
        ROUND(accurate_passes * 90.0 / NULLIF(minutes_played, 0), 2) AS accurate_passes_per_90,
        key_passes,
        ROUND(key_passes / NULLIF(matches_played, 0), 2)        AS key_passes_per_game,
        ROUND(key_passes * 90.0 / NULLIF(minutes_played, 0), 2) AS key_passes_per_90,
        total_long_balls,
        ROUND(total_long_balls / NULLIF(matches_played, 0), 2)        AS long_balls_per_game,
        ROUND(total_long_balls * 90.0 / NULLIF(minutes_played, 0), 2) AS long_balls_per_90,
        accurate_long_balls,
        ROUND(accurate_long_balls / NULLIF(matches_played, 0), 2)        AS accurate_long_balls_per_game,
        ROUND(accurate_long_balls * 90.0 / NULLIF(minutes_played, 0), 2) AS accurate_long_balls_per_90,
        total_crosses,
        ROUND(total_crosses / NULLIF(matches_played, 0), 2)        AS crosses_per_game,
        ROUND(total_crosses * 90.0 / NULLIF(minutes_played, 0), 2) AS crosses_per_90,
        accurate_crosses,
        ROUND(accurate_crosses / NULLIF(matches_played, 0), 2)        AS accurate_crosses_per_game,
        ROUND(accurate_crosses * 90.0 / NULLIF(minutes_played, 0), 2) AS accurate_crosses_per_90,
        ROUND(accurate_passes / NULLIF(total_passes, 0), 4)         AS pass_accuracy,
        ROUND(accurate_long_balls / NULLIF(total_long_balls, 0), 4) AS long_ball_accuracy,
        ROUND(accurate_crosses / NULLIF(total_crosses, 0), 4)       AS cross_accuracy,

        -- Passes por setor  (NOVO)
        accurate_own_half_passes,
        ROUND(accurate_own_half_passes / NULLIF(matches_played, 0), 2)        AS accurate_own_half_passes_per_game,
        ROUND(accurate_own_half_passes * 90.0 / NULLIF(minutes_played, 0), 2) AS accurate_own_half_passes_per_90,
        total_own_half_passes,
        ROUND(total_own_half_passes / NULLIF(matches_played, 0), 2)        AS total_own_half_passes_per_game,
        ROUND(total_own_half_passes * 90.0 / NULLIF(minutes_played, 0), 2) AS total_own_half_passes_per_90,
        accurate_opposition_half_passes,
        ROUND(accurate_opposition_half_passes / NULLIF(matches_played, 0), 2)        AS accurate_opposition_half_passes_per_game,
        ROUND(accurate_opposition_half_passes * 90.0 / NULLIF(minutes_played, 0), 2) AS accurate_opposition_half_passes_per_90,
        total_opposition_half_passes,
        ROUND(total_opposition_half_passes / NULLIF(matches_played, 0), 2)        AS total_opposition_half_passes_per_game,
        ROUND(total_opposition_half_passes * 90.0 / NULLIF(minutes_played, 0), 2) AS total_opposition_half_passes_per_90,
        ROUND(accurate_own_half_passes / NULLIF(total_own_half_passes, 0), 4)                  AS own_half_pass_accuracy,
        ROUND(accurate_opposition_half_passes / NULLIF(total_opposition_half_passes, 0), 4)    AS opposition_half_pass_accuracy,

        -- Defesa
        total_tackles,
        ROUND(total_tackles / NULLIF(matches_played, 0), 2)        AS tackles_per_game,
        ROUND(total_tackles * 90.0 / NULLIF(minutes_played, 0), 2) AS tackles_per_90,
        tackles_won,
        ROUND(tackles_won / NULLIF(matches_played, 0), 2)        AS tackles_won_per_game,
        ROUND(tackles_won * 90.0 / NULLIF(minutes_played, 0), 2) AS tackles_won_per_90,
        interceptions,
        ROUND(interceptions / NULLIF(matches_played, 0), 2)        AS interceptions_per_game,
        ROUND(interceptions * 90.0 / NULLIF(minutes_played, 0), 2) AS interceptions_per_90,
        total_clearances,
        ROUND(total_clearances / NULLIF(matches_played, 0), 2)        AS clearances_per_game,
        ROUND(total_clearances * 90.0 / NULLIF(minutes_played, 0), 2) AS clearances_per_90,
        outfielder_blocks,
        ROUND(outfielder_blocks / NULLIF(matches_played, 0), 2)        AS outfielder_blocks_per_game,
        ROUND(outfielder_blocks * 90.0 / NULLIF(minutes_played, 0), 2) AS outfielder_blocks_per_90,
        blocked_scoring_attempts,
        ROUND(blocked_scoring_attempts / NULLIF(matches_played, 0), 2)        AS blocked_scoring_attempts_per_game,
        ROUND(blocked_scoring_attempts * 90.0 / NULLIF(minutes_played, 0), 2) AS blocked_scoring_attempts_per_90,
        challenges_lost,
        ROUND(challenges_lost / NULLIF(matches_played, 0), 2)        AS challenges_lost_per_game,
        ROUND(challenges_lost * 90.0 / NULLIF(minutes_played, 0), 2) AS challenges_lost_per_90,
        last_man_tackles,
        ROUND(last_man_tackles / NULLIF(matches_played, 0), 2)        AS last_man_tackles_per_game,
        ROUND(last_man_tackles * 90.0 / NULLIF(minutes_played, 0), 2) AS last_man_tackles_per_90,
        errors_leading_to_shot,
        ROUND(errors_leading_to_shot / NULLIF(matches_played, 0), 2)        AS errors_leading_to_shot_per_game,
        ROUND(errors_leading_to_shot * 90.0 / NULLIF(minutes_played, 0), 2) AS errors_leading_to_shot_per_90,
        errors_leading_to_goal,
        ROUND(errors_leading_to_goal / NULLIF(matches_played, 0), 2)        AS errors_leading_to_goal_per_game,
        ROUND(errors_leading_to_goal * 90.0 / NULLIF(minutes_played, 0), 2) AS errors_leading_to_goal_per_90,
        clearances_off_line,
        ROUND(clearances_off_line / NULLIF(matches_played, 0), 2)        AS clearances_off_line_per_game,
        ROUND(clearances_off_line * 90.0 / NULLIF(minutes_played, 0), 2) AS clearances_off_line_per_90,

        -- Duelos
        duels_won,
        ROUND(duels_won / NULLIF(matches_played, 0), 2)        AS duels_won_per_game,
        ROUND(duels_won * 90.0 / NULLIF(minutes_played, 0), 2) AS duels_won_per_90,
        duels_lost,
        ROUND(duels_lost / NULLIF(matches_played, 0), 2)        AS duels_lost_per_game,
        ROUND(duels_lost * 90.0 / NULLIF(minutes_played, 0), 2) AS duels_lost_per_90,
        duels_won + duels_lost AS total_duels,
        ROUND((duels_won + duels_lost) / NULLIF(matches_played, 0), 2)        AS duels_per_game,
        ROUND((duels_won + duels_lost) * 90.0 / NULLIF(minutes_played, 0), 2) AS duels_per_90,
        ROUND(duels_won / NULLIF(duels_won + duels_lost, 0), 4)                AS duel_win_rate,
        aerial_duels_won,
        ROUND(aerial_duels_won / NULLIF(matches_played, 0), 2)        AS aerial_duels_won_per_game,
        ROUND(aerial_duels_won * 90.0 / NULLIF(minutes_played, 0), 2) AS aerial_duels_won_per_90,
        aerial_duels_lost,
        ROUND(aerial_duels_lost / NULLIF(matches_played, 0), 2)        AS aerial_duels_lost_per_game,
        ROUND(aerial_duels_lost * 90.0 / NULLIF(minutes_played, 0), 2) AS aerial_duels_lost_per_90,
        aerial_duels_won + aerial_duels_lost AS total_aerial_duels,
        ROUND((aerial_duels_won + aerial_duels_lost) / NULLIF(matches_played, 0), 2)        AS aerial_duels_per_game,
        ROUND((aerial_duels_won + aerial_duels_lost) * 90.0 / NULLIF(minutes_played, 0), 2) AS aerial_duels_per_90,
        ROUND(aerial_duels_won / NULLIF(aerial_duels_won + aerial_duels_lost, 0), 4)        AS aerial_duel_win_rate,
        (duels_won + duels_lost) - (aerial_duels_won + aerial_duels_lost) AS ground_duels,
        ROUND(((duels_won + duels_lost) - (aerial_duels_won + aerial_duels_lost)) / NULLIF(matches_played, 0), 2)        AS ground_duels_per_game,
        ROUND(((duels_won + duels_lost) - (aerial_duels_won + aerial_duels_lost)) * 90.0 / NULLIF(minutes_played, 0), 2) AS ground_duels_per_90,
        duels_won - aerial_duels_won AS ground_duels_won,
        ROUND((duels_won - aerial_duels_won) / NULLIF(matches_played, 0), 2)        AS ground_duels_won_per_game,
        ROUND((duels_won - aerial_duels_won) * 90.0 / NULLIF(minutes_played, 0), 2) AS ground_duels_won_per_90,
        duels_lost - aerial_duels_lost AS ground_duels_lost,
        ROUND((duels_lost - aerial_duels_lost) / NULLIF(matches_played, 0), 2)        AS ground_duels_lost_per_game,
        ROUND((duels_lost - aerial_duels_lost) * 90.0 / NULLIF(minutes_played, 0), 2) AS ground_duels_lost_per_90,
        ROUND((duels_won - aerial_duels_won) / NULLIF((duels_won + duels_lost) - (aerial_duels_won + aerial_duels_lost), 0), 4) AS ground_duel_win_rate,
        total_contests,
        ROUND(total_contests / NULLIF(matches_played, 0), 2)        AS contests_per_game,
        ROUND(total_contests * 90.0 / NULLIF(minutes_played, 0), 2) AS contests_per_90,
        contests_won,
        ROUND(contests_won / NULLIF(matches_played, 0), 2)        AS contests_won_per_game,
        ROUND(contests_won * 90.0 / NULLIF(minutes_played, 0), 2) AS contests_won_per_90,
        ROUND(contests_won / NULLIF(total_contests, 0), 4)        AS contest_win_rate,

        -- Recuperação / posse
        ball_recoveries,
        ROUND(ball_recoveries / NULLIF(matches_played, 0), 2)        AS ball_recoveries_per_game,
        ROUND(ball_recoveries * 90.0 / NULLIF(minutes_played, 0), 2) AS ball_recoveries_per_90,
        dispossessed,
        ROUND(dispossessed / NULLIF(matches_played, 0), 2)        AS dispossessed_per_game,
        ROUND(dispossessed * 90.0 / NULLIF(minutes_played, 0), 2) AS dispossessed_per_90,
        unsuccessful_touches,
        ROUND(unsuccessful_touches / NULLIF(matches_played, 0), 2)        AS unsuccessful_touches_per_game,
        ROUND(unsuccessful_touches * 90.0 / NULLIF(minutes_played, 0), 2) AS unsuccessful_touches_per_90,

        -- Condução / progressão
        ball_carries_count,
        ROUND(ball_carries_count / NULLIF(matches_played, 0), 2)        AS ball_carries_per_game,
        ROUND(ball_carries_count * 90.0 / NULLIF(minutes_played, 0), 2) AS ball_carries_per_90,
        total_ball_carries_distance,
        ROUND(total_ball_carries_distance / NULLIF(matches_played, 0), 2) AS ball_carries_distance_per_game,
        progressive_ball_carries_count,
        ROUND(progressive_ball_carries_count / NULLIF(matches_played, 0), 2)        AS progressive_carries_per_game,
        ROUND(progressive_ball_carries_count * 90.0 / NULLIF(minutes_played, 0), 2) AS progressive_carries_per_90,
        total_progressive_ball_carries_distance,
        ROUND(total_progressive_ball_carries_distance / NULLIF(matches_played, 0), 2) AS progressive_carry_distance_per_game,
        total_progression,
        ROUND(total_progression / NULLIF(matches_played, 0), 2)        AS progression_per_game,
        ROUND(total_progression * 90.0 / NULLIF(minutes_played, 0), 2) AS progression_per_90,
        best_ball_carry_progression,

        -- Disciplina
        fouls,
        ROUND(fouls / NULLIF(matches_played, 0), 2)        AS fouls_per_game,
        ROUND(fouls * 90.0 / NULLIF(minutes_played, 0), 2) AS fouls_per_90,
        was_fouled,
        ROUND(was_fouled / NULLIF(matches_played, 0), 2)        AS was_fouled_per_game,
        ROUND(was_fouled * 90.0 / NULLIF(minutes_played, 0), 2) AS was_fouled_per_90,
        offsides,
        ROUND(offsides / NULLIF(matches_played, 0), 2)        AS offsides_per_game,
        ROUND(offsides * 90.0 / NULLIF(minutes_played, 0), 2) AS offsides_per_90,
        penalties_conceded,
        ROUND(penalties_conceded / NULLIF(matches_played, 0), 2)        AS penalties_conceded_per_game,
        ROUND(penalties_conceded * 90.0 / NULLIF(minutes_played, 0), 2) AS penalties_conceded_per_90,
        penalties_won,
        ROUND(penalties_won / NULLIF(matches_played, 0), 2)        AS penalties_won_per_game,
        ROUND(penalties_won * 90.0 / NULLIF(minutes_played, 0), 2) AS penalties_won_per_90,
        penalties_missed,
        ROUND(penalties_missed / NULLIF(matches_played, 0), 2)        AS penalties_missed_per_game,
        ROUND(penalties_missed * 90.0 / NULLIF(minutes_played, 0), 2) AS penalties_missed_per_90,

        -- Disputa de pênaltis
        penalty_shootout_goals,
        penalty_shootout_misses,
        penalty_shootout_saves,

        -- Físico
        kilometers_covered,
        ROUND(kilometers_covered / NULLIF(matches_played, 0), 3) AS kilometers_covered_per_game,
        meters_covered_running_km,
        ROUND(meters_covered_running_km / NULLIF(matches_played, 0), 3) AS running_distance_per_game,
        meters_covered_high_speed_running_km,
        ROUND(meters_covered_high_speed_running_km / NULLIF(matches_played, 0), 3) AS high_speed_running_distance_per_game,
        meters_covered_sprinting_km,
        ROUND(meters_covered_sprinting_km / NULLIF(matches_played, 0), 3) AS sprinting_distance_per_game,
        number_of_sprints,
        ROUND(number_of_sprints / NULLIF(matches_played, 0), 2)        AS sprints_per_game,
        ROUND(number_of_sprints * 90.0 / NULLIF(minutes_played, 0), 2) AS sprints_per_90,
        top_speed,

        -- Goleiro
        saves,
        ROUND(saves / NULLIF(matches_played, 0), 2)        AS saves_per_game,
        ROUND(saves * 90.0 / NULLIF(minutes_played, 0), 2) AS saves_per_90,
        saved_shots_from_inside_box,
        ROUND(saved_shots_from_inside_box / NULLIF(matches_played, 0), 2)        AS saved_shots_inside_box_per_game,
        ROUND(saved_shots_from_inside_box * 90.0 / NULLIF(minutes_played, 0), 2) AS saved_shots_inside_box_per_90,
        good_high_claims,
        ROUND(good_high_claims / NULLIF(matches_played, 0), 2)        AS good_high_claims_per_game,
        ROUND(good_high_claims * 90.0 / NULLIF(minutes_played, 0), 2) AS good_high_claims_per_90,
        punches,
        ROUND(punches / NULLIF(matches_played, 0), 2)        AS punches_per_game,
        ROUND(punches * 90.0 / NULLIF(minutes_played, 0), 2) AS punches_per_90,
        crosses_not_claimed,
        ROUND(crosses_not_claimed / NULLIF(matches_played, 0), 2)        AS crosses_not_claimed_per_game,
        ROUND(crosses_not_claimed * 90.0 / NULLIF(minutes_played, 0), 2) AS crosses_not_claimed_per_90,
        total_keeper_sweeper,
        ROUND(total_keeper_sweeper / NULLIF(matches_played, 0), 2)        AS keeper_sweeper_per_game,
        ROUND(total_keeper_sweeper * 90.0 / NULLIF(minutes_played, 0), 2) AS keeper_sweeper_per_90,
        accurate_keeper_sweeper,
        ROUND(accurate_keeper_sweeper / NULLIF(matches_played, 0), 2)        AS accurate_keeper_sweeper_per_game,
        ROUND(accurate_keeper_sweeper * 90.0 / NULLIF(minutes_played, 0), 2) AS accurate_keeper_sweeper_per_90,
        penalties_faced,
        ROUND(penalties_faced / NULLIF(matches_played, 0), 2)        AS penalties_faced_per_game,
        ROUND(penalties_faced * 90.0 / NULLIF(minutes_played, 0), 2) AS penalties_faced_per_90,
        penalty_saves,
        ROUND(penalty_saves / NULLIF(matches_played, 0), 2)        AS penalty_saves_per_game,
        ROUND(penalty_saves * 90.0 / NULLIF(minutes_played, 0), 2) AS penalty_saves_per_90,

        -- Goleiro (complemento — NOVO)
        goals_conceded,
        ROUND(goals_conceded / NULLIF(matches_played, 0), 2)        AS goals_conceded_per_game,
        ROUND(goals_conceded * 90.0 / NULLIF(minutes_played, 0), 2) AS goals_conceded_per_90,
        goals_prevented,
        ROUND(goals_prevented / NULLIF(matches_played, 0), 3)        AS goals_prevented_per_game,
        ROUND(goals_prevented * 90.0 / NULLIF(minutes_played, 0), 3) AS goals_prevented_per_90,
        keeper_save_value,
        ROUND(keeper_save_value / NULLIF(matches_played, 0), 3)        AS keeper_save_value_per_game,
        ROUND(keeper_save_value * 90.0 / NULLIF(minutes_played, 0), 3) AS keeper_save_value_per_90

    FROM aggregated
)

SELECT * FROM metrics;