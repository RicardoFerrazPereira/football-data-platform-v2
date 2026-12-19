CREATE OR REPLACE VIEW main.vw_vasco_player_match_statistics AS

WITH player_stats_pivot AS (
    SELECT
        match_id,
        team_id,
        player_id,
        MAX(player_name) AS player_name,
        MAX("position") AS "position",

        -- Estatísticas básicas
        MAX(CASE WHEN statistic_name = 'minutesPlayed' THEN value_numeric END) AS minutes_played,
        MAX(CASE WHEN statistic_name = 'goals' THEN value_numeric END) AS goals,
        MAX(CASE WHEN statistic_name = 'goalAssist' THEN value_numeric END) AS assists,
        MAX(CASE WHEN statistic_name = 'expectedGoals' THEN value_numeric END) AS expected_goals,
        MAX(CASE WHEN statistic_name = 'expectedAssists' THEN value_numeric END) AS expected_assists,
        MAX(CASE WHEN statistic_name = 'rating' THEN value_numeric END) AS rating,

        -- Finalizações
        MAX(CASE WHEN statistic_name = 'totalShots' THEN value_numeric END) AS total_shots,
        MAX(CASE WHEN statistic_name = 'onTargetScoringAttempt' THEN value_numeric END) AS shots_on_target,
        MAX(CASE WHEN statistic_name = 'shotOffTarget' THEN value_numeric END) AS shots_off_target,
        MAX(CASE WHEN statistic_name = 'blockedScoringAttempt' THEN value_numeric END) AS blocked_scoring_attempts,
        MAX(CASE WHEN statistic_name = 'expectedGoalsOnTarget' THEN value_numeric END) AS expected_goals_on_target,
        MAX(CASE WHEN statistic_name = 'hitWoodwork' THEN value_numeric END) AS hit_woodwork,

        -- Passes e criação
        MAX(CASE WHEN statistic_name = 'accuratePass' THEN value_numeric END) AS accurate_passes,
        MAX(CASE WHEN statistic_name = 'totalPass' THEN value_numeric END) AS total_passes,
        MAX(CASE WHEN statistic_name = 'accurateCross' THEN value_numeric END) AS accurate_crosses,
        MAX(CASE WHEN statistic_name = 'accurateLongBalls' THEN value_numeric END) AS accurate_long_balls,
        MAX(CASE WHEN statistic_name = 'totalLongBalls' THEN value_numeric END) AS total_long_balls,
        MAX(CASE WHEN statistic_name = 'bigChanceCreated' THEN value_numeric END) AS big_chances_created,
        MAX(CASE WHEN statistic_name = 'bigChanceMissed' THEN value_numeric END) AS big_chances_missed,
        MAX(CASE WHEN statistic_name = 'keyPass' THEN value_numeric END) AS key_passes,
        MAX(CASE WHEN statistic_name = 'crossNotClaimed' THEN value_numeric END) AS crosses_not_claimed,
        MAX(CASE WHEN statistic_name = 'wasFouled' THEN value_numeric END) AS was_fouled,

        -- Passes por setor do campo
        MAX(CASE WHEN statistic_name = 'accurateOwnHalfPasses' THEN value_numeric END) AS accurate_own_half_passes,
        MAX(CASE WHEN statistic_name = 'totalOwnHalfPasses' THEN value_numeric END) AS total_own_half_passes,
        MAX(CASE WHEN statistic_name = 'accurateOppositionHalfPasses' THEN value_numeric END) AS accurate_opposition_half_passes,
        MAX(CASE WHEN statistic_name = 'totalOppositionHalfPasses' THEN value_numeric END) AS total_opposition_half_passes,

        -- Posse e condução
        MAX(CASE WHEN statistic_name = 'touches' THEN value_numeric END) AS touches,
        MAX(CASE WHEN statistic_name = 'possessionLostCtrl' THEN value_numeric END) AS possession_lost,
        MAX(CASE WHEN statistic_name = 'dispossessed' THEN value_numeric END) AS dispossessed,
        MAX(CASE WHEN statistic_name = 'unsuccessfulTouch' THEN value_numeric END) AS unsuccessful_touches,
        MAX(CASE WHEN statistic_name = 'ballCarriesCount' THEN value_numeric END) AS ball_carries_count,
        MAX(CASE WHEN statistic_name = 'bestBallCarryProgression' THEN value_numeric END) AS best_ball_carry_progression,
        MAX(CASE WHEN statistic_name = 'progressiveBallCarriesCount' THEN value_numeric END) AS progressive_ball_carries_count,
        MAX(CASE WHEN statistic_name = 'totalBallCarriesDistance' THEN value_numeric END) AS total_ball_carries_distance,
        MAX(CASE WHEN statistic_name = 'totalProgressiveBallCarriesDistance' THEN value_numeric END) AS total_progressive_ball_carries_distance,
        MAX(CASE WHEN statistic_name = 'totalProgression' THEN value_numeric END) AS total_progression,

        -- Desarmes, duelos e defesa
        MAX(CASE WHEN statistic_name = 'totalTackle' THEN value_numeric END) AS total_tackles,
        MAX(CASE WHEN statistic_name = 'wonTackle' THEN value_numeric END) AS tackles_won,
        MAX(CASE WHEN statistic_name = 'challengeLost' THEN value_numeric END) AS challenges_lost,
        MAX(CASE WHEN statistic_name = 'ballRecovery' THEN value_numeric END) AS ball_recoveries,
        MAX(CASE WHEN statistic_name = 'interceptionWon' THEN value_numeric END) AS interceptions,
        MAX(CASE WHEN statistic_name = 'duelWon' THEN value_numeric END) AS duels_won,
        MAX(CASE WHEN statistic_name = 'duelLost' THEN value_numeric END) AS duels_lost,
        MAX(CASE WHEN statistic_name = 'aerialWon' THEN value_numeric END) AS aerial_duels_won,
        MAX(CASE WHEN statistic_name = 'aerialLost' THEN value_numeric END) AS aerial_duels_lost,
        MAX(CASE WHEN statistic_name = 'totalClearance' THEN value_numeric END) AS total_clearances,
        MAX(CASE WHEN statistic_name = 'clearanceOffLine' THEN value_numeric END) AS clearances_off_line,
        MAX(CASE WHEN statistic_name = 'outfielderBlock' THEN value_numeric END) AS outfielder_blocks,
        MAX(CASE WHEN statistic_name = 'ownGoals' THEN value_numeric END) AS own_goals,
        MAX(CASE WHEN statistic_name = 'errorLeadToAGoal' THEN value_numeric END) AS errors_leading_to_goal,
        MAX(CASE WHEN statistic_name = 'errorLeadToAShot' THEN value_numeric END) AS errors_leading_to_shot,
        MAX(CASE WHEN statistic_name = 'lastManTackle' THEN value_numeric END) AS last_man_tackles,
        MAX(CASE WHEN statistic_name = 'totalContest' THEN value_numeric END) AS total_contests,
        MAX(CASE WHEN statistic_name = 'wonContest' THEN value_numeric END) AS contests_won,

        -- Cruzamentos
        MAX(CASE WHEN statistic_name = 'totalCross' THEN value_numeric END) AS total_crosses,

        -- Faltas e impedimentos
        MAX(CASE WHEN statistic_name = 'fouls' THEN value_numeric END) AS fouls,
        MAX(CASE WHEN statistic_name = 'totalOffside' THEN value_numeric END) AS offsides,

        -- Goleiros
        MAX(CASE WHEN statistic_name = 'saves' THEN value_numeric END) AS saves,
        MAX(CASE WHEN statistic_name = 'penaltySave' THEN value_numeric END) AS penalty_saves,
        MAX(CASE WHEN statistic_name = 'penaltyFaced' THEN value_numeric END) AS penalties_faced,
        MAX(CASE WHEN statistic_name = 'savedShotsFromInsideTheBox' THEN value_numeric END) AS saved_shots_from_inside_box,
        MAX(CASE WHEN statistic_name = 'goodHighClaim' THEN value_numeric END) AS good_high_claims,
        MAX(CASE WHEN statistic_name = 'punches' THEN value_numeric END) AS punches,
        MAX(CASE WHEN statistic_name = 'totalKeeperSweeper' THEN value_numeric END) AS total_keeper_sweeper,
        MAX(CASE WHEN statistic_name = 'accurateKeeperSweeper' THEN value_numeric END) AS accurate_keeper_sweeper,

        -- Goleiro (complemento)
        MAX(CASE WHEN statistic_name = 'goalsConceded' THEN value_numeric END) AS goals_conceded,
        MAX(CASE WHEN statistic_name = 'goalsPrevented' THEN value_numeric END) AS goals_prevented,
        MAX(CASE WHEN statistic_name = 'keeperSaveValue' THEN value_numeric END) AS keeper_save_value,

        -- Métricas físicas
        MAX(CASE WHEN statistic_name = 'kilometersCovered' THEN value_numeric END) AS kilometers_covered,
        MAX(CASE WHEN statistic_name = 'metersCoveredHighSpeedRunningKm' THEN value_numeric END) AS meters_covered_high_speed_running_km,
        MAX(CASE WHEN statistic_name = 'metersCoveredRunningKm' THEN value_numeric END) AS meters_covered_running_km,
        MAX(CASE WHEN statistic_name = 'metersCoveredSprintingKm' THEN value_numeric END) AS meters_covered_sprinting_km,
        MAX(CASE WHEN statistic_name = 'numberOfSprints' THEN value_numeric END) AS number_of_sprints,
        MAX(CASE WHEN statistic_name = 'topSpeed' THEN value_numeric END) AS top_speed,

        -- Pênaltis
        MAX(CASE WHEN statistic_name = 'penaltyConceded' THEN value_numeric END) AS penalties_conceded,
        MAX(CASE WHEN statistic_name = 'penaltyMiss' THEN value_numeric END) AS penalties_missed,
        MAX(CASE WHEN statistic_name = 'penaltyWon' THEN value_numeric END) AS penalties_won,
        MAX(CASE WHEN statistic_name = 'penaltyShootoutGoal' THEN value_numeric END) AS penalty_shootout_goals,
        MAX(CASE WHEN statistic_name = 'penaltyShootoutMiss' THEN value_numeric END) AS penalty_shootout_misses,
        MAX(CASE WHEN statistic_name = 'penaltyShootoutSave' THEN value_numeric END) AS penalty_shootout_saves

    FROM main.player_statistics
    WHERE team_id = 1974
    GROUP BY match_id, team_id, player_id
),

vasco_matches AS (
    SELECT
        match_id, match_date, tournament_id, tournament_name, season_id, season_name,
        CASE WHEN home_team_id = 1974 THEN 'HOME'
             WHEN away_team_id = 1974 THEN 'AWAY' END AS venue,
        CASE WHEN home_team_id = 1974 THEN away_team_id
             WHEN away_team_id = 1974 THEN home_team_id END AS opponent_team_id,
        CASE WHEN home_team_id = 1974 THEN away_team_name
             WHEN away_team_id = 1974 THEN home_team_name END AS opponent_team_name
    FROM main.matches
    WHERE home_team_id = 1974 OR away_team_id = 1974
),

joined AS (
    SELECT
        ps.* EXCLUDE (player_name, "position"),
        vm.match_date, 
        vm.tournament_id, 
        vm.tournament_name,
        vm.season_id, 
        vm.season_name, 
        vm.venue,
        vm.opponent_team_id, 
        vm.opponent_team_name,
        COALESCE(p.player_name, ps.player_name) AS player_name,
        COALESCE(p."position", ps."position")   AS "position",
        p.short_name, 
        p.country_name,
        (ps.minutes_played IS NOT NULL AND ps.minutes_played > 0) AS did_play
    FROM player_stats_pivot ps
    INNER JOIN vasco_matches vm ON ps.match_id = vm.match_id
    LEFT JOIN main.players p    ON ps.player_id = p.player_id
)

SELECT
    -- Contexto
    match_id, match_date, tournament_id, tournament_name, season_id, season_name,
    venue, opponent_team_id, opponent_team_name,
    team_id, player_id, player_name, "position", short_name, country_name,
    minutes_played, did_play,

    -- Estatísticas básicas
    CASE WHEN did_play THEN COALESCE(goals, 0)   ELSE NULL END AS goals,
    CASE WHEN did_play THEN COALESCE(assists, 0) ELSE NULL END AS assists,
    expected_goals, expected_assists, rating,

    -- Finalizações
    CASE WHEN did_play THEN COALESCE(total_shots, 0)              ELSE NULL END AS total_shots,
    CASE WHEN did_play THEN COALESCE(shots_on_target, 0)          ELSE NULL END AS shots_on_target,
    CASE WHEN did_play THEN COALESCE(shots_off_target, 0)         ELSE NULL END AS shots_off_target,
    CASE WHEN did_play THEN COALESCE(blocked_scoring_attempts, 0) ELSE NULL END AS blocked_scoring_attempts,
    expected_goals_on_target,
    CASE WHEN did_play THEN COALESCE(hit_woodwork, 0)             ELSE NULL END AS hit_woodwork,

    -- Passes e criação
    CASE WHEN did_play THEN COALESCE(accurate_passes, 0)          ELSE NULL END AS accurate_passes,
    CASE WHEN did_play THEN COALESCE(total_passes, 0)             ELSE NULL END AS total_passes,
    CASE WHEN did_play THEN COALESCE(accurate_crosses, 0)         ELSE NULL END AS accurate_crosses,
    CASE WHEN did_play THEN COALESCE(accurate_long_balls, 0)      ELSE NULL END AS accurate_long_balls,
    CASE WHEN did_play THEN COALESCE(total_long_balls, 0)         ELSE NULL END AS total_long_balls,
    CASE WHEN did_play THEN COALESCE(big_chances_created, 0)      ELSE NULL END AS big_chances_created,
    CASE WHEN did_play THEN COALESCE(big_chances_missed, 0)       ELSE NULL END AS big_chances_missed,
    CASE WHEN did_play THEN COALESCE(key_passes, 0)               ELSE NULL END AS key_passes,
    CASE WHEN did_play THEN COALESCE(crosses_not_claimed, 0)      ELSE NULL END AS crosses_not_claimed,
    CASE WHEN did_play THEN COALESCE(was_fouled, 0)               ELSE NULL END AS was_fouled,

    -- Passes por setor do campo
    CASE WHEN did_play THEN COALESCE(accurate_own_half_passes, 0)        ELSE NULL END AS accurate_own_half_passes,
    CASE WHEN did_play THEN COALESCE(total_own_half_passes, 0)           ELSE NULL END AS total_own_half_passes,
    CASE WHEN did_play THEN COALESCE(accurate_opposition_half_passes, 0) ELSE NULL END AS accurate_opposition_half_passes,
    CASE WHEN did_play THEN COALESCE(total_opposition_half_passes, 0)    ELSE NULL END AS total_opposition_half_passes,

    -- Posse e condução
    CASE WHEN did_play THEN COALESCE(touches, 0)                        ELSE NULL END AS touches,
    CASE WHEN did_play THEN COALESCE(possession_lost, 0)                ELSE NULL END AS possession_lost,
    CASE WHEN did_play THEN COALESCE(dispossessed, 0)                   ELSE NULL END AS dispossessed,
    CASE WHEN did_play THEN COALESCE(unsuccessful_touches, 0)           ELSE NULL END AS unsuccessful_touches,
    CASE WHEN did_play THEN COALESCE(ball_carries_count, 0)             ELSE NULL END AS ball_carries_count,
    best_ball_carry_progression,
    CASE WHEN did_play THEN COALESCE(progressive_ball_carries_count, 0) ELSE NULL END AS progressive_ball_carries_count,
    total_ball_carries_distance,
    total_progressive_ball_carries_distance,
    CASE WHEN did_play THEN COALESCE(total_progression, 0)              ELSE NULL END AS total_progression,

    -- Desarmes, duelos e defesa
    CASE WHEN did_play THEN COALESCE(total_tackles, 0)          ELSE NULL END AS total_tackles,
    CASE WHEN did_play THEN COALESCE(tackles_won, 0)            ELSE NULL END AS tackles_won,
    CASE WHEN did_play THEN COALESCE(challenges_lost, 0)        ELSE NULL END AS challenges_lost,
    CASE WHEN did_play THEN COALESCE(ball_recoveries, 0)        ELSE NULL END AS ball_recoveries,
    CASE WHEN did_play THEN COALESCE(interceptions, 0)          ELSE NULL END AS interceptions,
    CASE WHEN did_play THEN COALESCE(duels_won, 0)              ELSE NULL END AS duels_won,
    CASE WHEN did_play THEN COALESCE(duels_lost, 0)             ELSE NULL END AS duels_lost,
    CASE WHEN did_play THEN COALESCE(aerial_duels_won, 0)       ELSE NULL END AS aerial_duels_won,
    CASE WHEN did_play THEN COALESCE(aerial_duels_lost, 0)      ELSE NULL END AS aerial_duels_lost,
    CASE WHEN did_play THEN COALESCE(total_clearances, 0)       ELSE NULL END AS total_clearances,
    CASE WHEN did_play THEN COALESCE(clearances_off_line, 0)    ELSE NULL END AS clearances_off_line,
    CASE WHEN did_play THEN COALESCE(outfielder_blocks, 0)      ELSE NULL END AS outfielder_blocks,
    CASE WHEN did_play THEN COALESCE(own_goals, 0)              ELSE NULL END AS own_goals,
    CASE WHEN did_play THEN COALESCE(errors_leading_to_goal, 0) ELSE NULL END AS errors_leading_to_goal,
    CASE WHEN did_play THEN COALESCE(errors_leading_to_shot, 0) ELSE NULL END AS errors_leading_to_shot,
    CASE WHEN did_play THEN COALESCE(last_man_tackles, 0)       ELSE NULL END AS last_man_tackles,
    CASE WHEN did_play THEN COALESCE(total_contests, 0)         ELSE NULL END AS total_contests,
    CASE WHEN did_play THEN COALESCE(contests_won, 0)           ELSE NULL END AS contests_won,

    -- Cruzamentos
    CASE WHEN did_play THEN COALESCE(total_crosses, 0) ELSE NULL END AS total_crosses,

    -- Faltas e impedimentos
    CASE WHEN did_play THEN COALESCE(fouls, 0)    ELSE NULL END AS fouls,
    CASE WHEN did_play THEN COALESCE(offsides, 0) ELSE NULL END AS offsides,

    -- Goleiros
    CASE WHEN did_play THEN COALESCE(saves, 0)                       ELSE NULL END AS saves,
    CASE WHEN did_play THEN COALESCE(penalty_saves, 0)               ELSE NULL END AS penalty_saves,
    CASE WHEN did_play THEN COALESCE(penalties_faced, 0)             ELSE NULL END AS penalties_faced,
    CASE WHEN did_play THEN COALESCE(saved_shots_from_inside_box, 0) ELSE NULL END AS saved_shots_from_inside_box,
    CASE WHEN did_play THEN COALESCE(good_high_claims, 0)            ELSE NULL END AS good_high_claims,
    CASE WHEN did_play THEN COALESCE(punches, 0)                     ELSE NULL END AS punches,
    CASE WHEN did_play THEN COALESCE(total_keeper_sweeper, 0)        ELSE NULL END AS total_keeper_sweeper,
    CASE WHEN did_play THEN COALESCE(accurate_keeper_sweeper, 0)     ELSE NULL END AS accurate_keeper_sweeper,
    CASE WHEN did_play THEN COALESCE(goals_conceded, 0)              ELSE NULL END AS goals_conceded,
    goals_prevented,
    keeper_save_value,

    -- Métricas físicas
    kilometers_covered,
    meters_covered_high_speed_running_km,
    meters_covered_running_km,
    meters_covered_sprinting_km,
    CASE WHEN did_play THEN COALESCE(number_of_sprints, 0) ELSE NULL END AS number_of_sprints,
    top_speed,

    -- Pênaltis
    CASE WHEN did_play THEN COALESCE(penalties_conceded, 0)      ELSE NULL END AS penalties_conceded,
    CASE WHEN did_play THEN COALESCE(penalties_missed, 0)        ELSE NULL END AS penalties_missed,
    CASE WHEN did_play THEN COALESCE(penalties_won, 0)           ELSE NULL END AS penalties_won,
    CASE WHEN did_play THEN COALESCE(penalty_shootout_goals, 0)  ELSE NULL END AS penalty_shootout_goals,
    CASE WHEN did_play THEN COALESCE(penalty_shootout_misses, 0) ELSE NULL END AS penalty_shootout_misses,
    CASE WHEN did_play THEN COALESCE(penalty_shootout_saves, 0)  ELSE NULL END AS penalty_shootout_saves

FROM joined;