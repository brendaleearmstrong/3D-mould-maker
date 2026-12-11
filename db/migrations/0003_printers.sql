-- Starter printer list. Build volumes are from memory, not checked against each manual:
-- from_memory = true, and the lab tells children and parents to check theirs.
INSERT INTO printer_profiles (name, kind, bed_x_mm, bed_y_mm, bed_z_mm, from_memory) VALUES
  ('Bambu Lab A1 mini',        'filament', 180, 180, 180, true),
  ('Bambu Lab A1',             'filament', 256, 256, 256, true),
  ('Bambu Lab P1S',            'filament', 256, 256, 256, true),
  ('Bambu Lab X1 Carbon',      'filament', 256, 256, 256, true),
  ('Prusa MINI+',              'filament', 180, 180, 180, true),
  ('Prusa MK4',                'filament', 250, 210, 220, true),
  ('Prusa CORE One',           'filament', 250, 220, 270, true),
  ('Creality Ender-3 V3 SE',   'filament', 220, 220, 250, true),
  ('Creality K1',              'filament', 220, 220, 250, true),
  ('Anycubic Kobra 2 Neo',     'filament', 220, 220, 250, true),
  ('Elegoo Neptune 4 Pro',     'filament', 225, 225, 265, true),
  ('Elegoo Mars 4',            'resin',    153, 77,  175, true),
  ('Elegoo Saturn 3',          'resin',    218, 122, 250, true),
  ('Anycubic Photon Mono M5s', 'resin',    218, 123, 200, true),
  ('Formlabs Form 3+',         'resin',    145, 145, 185, true);
