-- Demand per OA: car-owning households likely without off-street parking.
-- No-driveway proxy: flats of any kind plus terraced houses (TS044); assumed independent of car ownership (TS045).
DROP TABLE IF EXISTS model.demand;
CREATE TABLE model.demand AS
WITH hh AS (
    SELECT a.oa21cd,
           a.accommodation_type_total_all_households AS households,
           a.accommodation_type_terraced
             + a.accommodation_type_in_a_purpose_built_block_of_flats_or_tenemen
             + a.accommodation_type_part_of_a_converted_or_shared_house_includin
             + a.accommodation_type_part_of_another_converted_building_for_examp
             + a.accommodation_type_in_a_commercial_building_for_example_in_an_o AS no_drive_hh,
           c.number_of_cars_or_vans_total_all_households
             - c.number_of_cars_or_vans_no_cars_or_vans_in_household AS car_hh
    FROM raw.census_ts044 a
    JOIN raw.census_ts045 c USING (oa21cd)
),
latest AS (
    SELECT max(quarter) AS q FROM raw.veh0145
),
ev AS (
    -- privately kept plug-in vehicles per LSOA, latest quarter; suppressed cells are null
    SELECT d.lsoa21cd, sum(d.vehicles) AS ev_private
    FROM raw.veh0145 d, latest
    WHERE d.quarter = latest.q AND d.fuel = 'Total' AND d.keepership = 'Private'
    GROUP BY d.lsoa21cd
)
SELECT p.oa21cd,
       p.lsoa21cd,
       p.lad_code,
       h.households,
       h.car_hh,
       h.no_drive_hh,
       round(h.no_drive_hh::numeric / NULLIF(h.households, 0), 3) AS no_drive_share,
       coalesce(h.car_hh * h.no_drive_hh::float8 / NULLIF(h.households, 0), 0) AS demand,
       -- LSOA plug-in count shared out by car-owning households
       ev.ev_private * h.car_hh::float8
         / NULLIF(sum(h.car_hh) OVER (PARTITION BY p.lsoa21cd), 0) AS ev_now,
       (SELECT q FROM latest) AS ev_quarter,
       s.node_id,
       s.snap_m,
       p.geom
FROM ref.oa_pwc p
JOIN hh h USING (oa21cd)
LEFT JOIN ev USING (lsoa21cd)
LEFT JOIN net.oa_snap s USING (oa21cd);

ALTER TABLE model.demand ADD PRIMARY KEY (oa21cd);
CREATE INDEX demand_geom_idx ON model.demand USING gist (geom);
