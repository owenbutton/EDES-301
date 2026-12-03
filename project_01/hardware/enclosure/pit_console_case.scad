// --------------------------------------------------------------------------
// Beer Bike Pit Console - 3D printable enclosure (OpenSCAD)
// --------------------------------------------------------------------------
// Copyright 2026 Owen Button  (BSD 3-Clause)
//
// Two parts:  BASE (open box with screw posts)  +  LID (top panel with the
// screen window and button holes, screen standoffs underneath).
//
//   Lid layout: screen top-left, START / UNDO to its right, and the three
//   30 mm buttons along the front in course order:
//   RIDER OUT (pit start line) - LAP (track finish line) - RIDER IN (pit finish line)
//
//   1. MEASURE YOUR PARTS with calipers and fix the numbers in the
//      "Measure these" section.  The defaults are for the Adafruit 1770
//      2.8" TFT breakout and Adafruit-style 30 mm arcade buttons.
//   2. In OpenSCAD set part = "base", press F6 then F7 to export STL.
//      Then set part = "lid", F6, F7.
//   3. Print both flat side down, PLA, 0.2 mm layers, 20 % infill.
//      The lid prints top-face-down, so its outer face comes out smooth.
//      Neither part needs supports.
// --------------------------------------------------------------------------

part = "both";          // "base", "lid", "holetest", or "both" (preview only)
                        // holetest = small plate with 24/26/28/30/32 mm holes:
                        // print it first (~15 min) to find which hole your
                        // arcade buttons need, then set big_btn_d below.

// ===================== Measure these =====================================
// Which screen?  "2.8" = Adafruit 1770 (ILI9341)   "3.5" = Adafruit 2050 (HX8357D)
screen = "3.5";

// TFT breakout board.  The 2.8" numbers are Adafruit's published ones.
// The 3.5" PCB is 97 x 56 mm, but its MOUNTING HOLES ARE ESTIMATES:
// measure your board's hole spacing and fix tft_hole_dx / tft_hole_dy.
is35 = (screen == "3.5");
tft_board_w   = is35 ? 97.0 : 81.3;   // board width  (long side, mm)
tft_board_h   = is35 ? 56.0 : 62.5;   // board height (mm)
tft_hole_dx   = is35 ? 90.0 : 76.2;   // mounting hole spacing, long side   (3.5": MEASURE)
tft_hole_dy   = is35 ? 49.0 : 57.2;   // mounting hole spacing, short side  (3.5": MEASURE)
tft_hole_d    = 2.6;                  // M2.5 screw pilot (self-tapping into PLA)
tft_glass_h   = 4.0;                  // PCB top surface to top of the glass
win_w         = is35 ? 75.0 : 59.0;   // viewing window = active area + ~1.5 mm
win_h         = is35 ? 50.5 : 45.0;   //   (2.8": 57.6 x 43.2   3.5": 73.4 x 49.0)
win_off_x     = 0.0;    // shift window if the glass is not centered on the board
win_off_y     = 0.0;

// Buttons
big_btn_d     = 30.2;   // 30 mm arcade button hole (test-fit; 30.0-30.5)
small_btn_d   = 12.2;   // 12 mm panel-mount pushbutton. For 6x6 mm tactile
                        // switches use ~4 and glue the switch behind the hole.

// 7-segment pit timer (Adafruit 0.56" 4-digit backpack) on the BACK wall,
// facing the pit crew.  Window = the digit area; glue the display behind it.
seg_win_w = 48; seg_win_h = 18;   // measure your display's digit face
seg_cx    = 118;                  // along the back wall (x)
seg_cz    = 26;                   // height of window center above the floor

// Cable / port openings
usb_w = 13; usb_h = 8;  // micro-USB plug clearance (back wall)
usb_z = 12;             // height of USB slot center above the floor
sensor_hole_d = 7;      // light-sensor cable hole (right wall)

// ===================== Box size ==========================================
L      = 175;           // outside length (x)
D      = 120;           // outside depth  (y)
H_base = 70;            // base height incl. floor.  EG Starts square LED buttons
                        // measure 65 mm deep, so they need ~67 mm under the lid.
                        // (Small round snap-in buttons only need 46.)
wall   = 2.4;
floor_t= 2.4;
lid_t  = 3.0;
lip_h  = 4.0;           // lid lip that drops inside the base walls
fit    = 0.35;          // clearance between lip and walls
post_d = 8;             // corner screw posts
screw_pilot = 2.6;      // M3 self-tapping pilot in posts
screw_clear = 3.4;      // M3 clearance in lid
corner_r = 6;

$fn = 64;

// ===================== Layout on the top face ============================
// (origin = lower-left outside corner of the box, looking down at the lid)
// Three big buttons along the front edge, in course order left -> right:
//   RIDER OUT (pit start line)   LAP (track finish line)   RIDER IN (pit finish line)
tft_cx = 62;  tft_cy = 81;          // screen board center (back left)
out_cx = 32;  out_cy = 24;          // RIDER OUT
lap_cx = 84;  lap_cy = 24;          // LAP (middle = easiest to hit)
in_cx  = 136; in_cy  = 24;          // RIDER IN
start_cx = 150; start_cy = 96;      // START / SETUP (right of screen)
undo_cx  = 150; undo_cy  = 66;      // UNDO

// ===================== Helpers ===========================================
module rounded_box(l, d, h, r) {
    hull() for (x = [r, l - r], y = [r, d - r])
        translate([x, y, 0]) cylinder(r = r, h = h);
}

post_xy = [[wall + post_d/2, wall + post_d/2],
           [L - wall - post_d/2, wall + post_d/2],
           [wall + post_d/2, D - wall - post_d/2],
           [L - wall - post_d/2, D - wall - post_d/2]];

// ===================== BASE ==============================================
module base() {
    difference() {
        rounded_box(L, D, H_base, corner_r);
        // hollow
        translate([wall, wall, floor_t])
            rounded_box(L - 2*wall, D - 2*wall, H_base, corner_r - wall);
        // micro-USB slot (back wall, left half - put the PocketBeagle here)
        translate([40 - usb_w/2, D - wall - 1, floor_t + usb_z - usb_h/2])
            cube([usb_w, wall + 2, usb_h]);
        // 7-segment pit timer window (back wall)
        translate([seg_cx - seg_win_w/2, D - wall - 1, floor_t + seg_cz - seg_win_h/2])
            cube([seg_win_w, wall + 2, seg_win_h]);
        // light-sensor cable (right wall)
        translate([L - wall - 1, D/2, floor_t + 14]) rotate([0, 90, 0])
            cylinder(d = sensor_hole_d, h = wall + 2);
        // vents in the floor
        for (i = [0:5])
            translate([60 + i*9, 30, -1]) cube([4, 45, floor_t + 2]);
        // label recess on the bottom
        translate([L/2, 12, -0.01]) linear_extrude(0.6)
            mirror([1, 0, 0]) text("BEER BIKE PIT CONSOLE  EDES301", size = 5,
                                   halign = "center", font = "Liberation Sans:style=Bold");
    }
    // corner screw posts
    for (p = post_xy) translate([p[0], p[1], 0]) difference() {
        cylinder(d = post_d, h = H_base);
        translate([0, 0, floor_t]) cylinder(d = screw_pilot, h = H_base);
    }
}

// ===================== LID ===============================================
module lid() {
    difference() {
        union() {
            rounded_box(L, D, lid_t, corner_r);
            // lip that fits inside the base
            translate([0, 0, -lip_h]) difference() {
                translate([wall + fit, wall + fit, 0])
                    rounded_box(L - 2*(wall + fit), D - 2*(wall + fit), lip_h,
                                corner_r - wall);
                translate([wall + fit + 2, wall + fit + 2, -1])
                    rounded_box(L - 2*(wall + fit + 2), D - 2*(wall + fit + 2),
                                lip_h + 2, corner_r - wall - 2);
            }
        }
        // screen window (with a chamfer on the outside face)
        translate([tft_cx + win_off_x, tft_cy + win_off_y, -lip_h - 1])
            hull() {
                translate([-win_w/2, -win_h/2, 0]) cube([win_w, win_h, lip_h + 1 + lid_t - 1]);
                translate([-win_w/2 - 1, -win_h/2 - 1, lip_h + 1 + lid_t - 0.01])
                    cube([win_w + 2, win_h + 2, 0.02]);
            }
        // buttons
        for (b = [[lap_cx, lap_cy], [out_cx, out_cy], [in_cx, in_cy]])
            translate([b[0], b[1], -lip_h - 1]) cylinder(d = big_btn_d, h = lid_t + lip_h + 2);
        for (b = [[start_cx, start_cy], [undo_cx, undo_cy]])
            translate([b[0], b[1], -lip_h - 1]) cylinder(d = small_btn_d, h = lid_t + lip_h + 2);
        // corner screws (and notch the lip around the posts)
        for (p = post_xy) translate([p[0], p[1], -lip_h - 1]) {
            cylinder(d = screw_clear, h = lid_t + lip_h + 2);
            cylinder(d = post_d + 1, h = lip_h + 1);
        }
        // engraved labels on the top face
        lbl = [["RIDER OUT", out_cx, out_cy + big_btn_d/2 + 2.5],
               ["LAP", lap_cx, lap_cy + big_btn_d/2 + 2.5],
               ["RIDER IN", in_cx, in_cy + big_btn_d/2 + 2.5],
               ["START", start_cx, start_cy - small_btn_d/2 - 6.5],
               ["UNDO", undo_cx, undo_cy - small_btn_d/2 - 6.5]];
        for (t = lbl)
            translate([t[1], t[2], lid_t - 0.6]) linear_extrude(1)
                text(t[0], size = 4.2, halign = (len(t) > 3 ? t[3] : "center"),
                     font = "Liberation Sans:style=Bold");
    }
    // screen standoffs under the lid (board hangs from these with M2.5 screws)
    for (sx = [-1, 1], sy = [-1, 1])
        translate([tft_cx + sx*tft_hole_dx/2, tft_cy + sy*tft_hole_dy/2, -tft_glass_h])
            difference() {
                cylinder(d = 5.5, h = tft_glass_h);
                translate([0, 0, -1]) cylinder(d = tft_hole_d, h = tft_glass_h + 2);
            }
}

// ===================== Hole test plate ===================================
module holetest() {
    sizes = [24, 26, 28, 30, 32];
    difference() {
        rounded_box(5 * 38 + 6, 44, lid_t, 4);
        for (i = [0:4]) {
            translate([22 + i * 38, 24, -1]) cylinder(d = sizes[i] + 0.2, h = lid_t + 2);
            translate([22 + i * 38, 3, lid_t - 0.6]) linear_extrude(1)
                text(str(sizes[i]), size = 4, halign = "center",
                     font = "Liberation Sans:style=Bold");
        }
    }
}

// ===================== Output ============================================
if (part == "holetest") holetest();
else if (part == "base") base();
else if (part == "lid") translate([0, 0, lid_t]) mirror([0, 0, 1]) lid();   // print top-face-down
else {
    color("SlateGray") base();
    color("Gainsboro") translate([0, 0, H_base + 25]) lid();
}
