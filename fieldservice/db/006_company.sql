-- Rates and prices are made up for this project. The owner changes them to the real ones.

insert into branch (id, code, name, time_zone, labor_cents_per_hour, tax_rate) values
  (1, 'L', 'Louisville',    'America/Kentucky/Louisville', 11000, 0.06000),
  (2, 'N', 'Nashville',     'America/Chicago',             11500, 0.07000),
  (3, 'X', 'Lexington',     'America/Kentucky/Louisville', 10500, 0.06000),
  (4, 'E', 'Evansville',    'America/Chicago',             10000, 0.07000),
  (5, 'B', 'Bowling Green', 'America/Chicago',              9800, 0.06000);

insert into job_kind (id, name, planned_minutes, urgent, customers_pick) values
  (1, 'No heat', 120, true, true),
  (2, 'No cooling', 120, true, true),
  (3, 'Water leak', 90, true, true),
  (4, 'Strange noise', 60, false, true),
  (5, 'Tune-up', 60, false, true),
  (6, 'Thermostat', 60, false, true),
  (7, 'Filter change', 30, false, false),
  (8, 'Blower motor', 150, false, false),
  (9, 'New system, one day', 420, false, false);

insert into part (id, name, price_cents) values
  (1, 'Flame sensor', 4800),
  (2, 'Air filter 16x25', 1850),
  (3, 'Run capacitor', 2450),
  (4, 'Hot surface igniter', 6700),
  (5, 'Blower motor', 38500),
  (6, 'Thermostat, basic', 7900),
  (7, 'Thermostat, wireless', 18900),
  (8, 'Contactor', 3900),
  (9, 'Condensate pump', 9800),
  (10, 'Gas valve', 24500);
