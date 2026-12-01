# RoastDesk

RoastDesk is a local photo workbench for visual roast-color checks on coffee bean trays.

Run `./start.sh`, then open [RoastDesk](http://127.0.0.1:19893/). The named data
volume stays available after `./start.sh stop`. The same desk can run with
`python -m roastdesk` on a Python 3.11 or 3.12 environment with the locked dependencies.

1. Import one overhead PNG or JPEG or open the labeled synthetic tray.
2. Set a crop by clicking two image corners. Update the tray separator and minimum
   area. Every contiguous dark footprint becomes one measured shape.
3. Click a source pixel or a table position to confirm what the photo shows. Inspect
   each shape's area, mean RGB, brightness and roast color band. Exclude sample
   fragments or bring them back. The histogram and summary count each included
   bean once. Crop or separator changes clear exclusions tied to the prior shapes.
4. Save the current setup for this tray. Save an inspection to retain its original
   settings and measurements in an immutable archive. Reopen it and download the
   original image, bean table or marked PNG.
5. Use Photo preparation for input alignment, composition and tonal correction.
   Its current result can open a new tray inspection while preserving preparation provenance.
6. Open **Tracer review** (`/traces`) for a post-shipment chain-of-custody check on
   three pre-shipment tracer beans. Mark the three origin beans, the tray's labeled
   center and the two fixed machine-base fiducials, then mark same-color candidates
   on the received photo. A tray pose is legal only when one orientation (original or
   a 180° half-turn about the marked center) and one shared translation explain all
   three beans at once within the tolerance; one received bean can never fill two
   candidates, and two matched beans never stand in for the third.
   * **Save inspection · keep clips (sealed)** retains the transport clips and the
     original layout for as-is handover; bottom codes stay unconfirmed.
   * **Save inspection · open clips (opened)** records the same-station return
     photo, the two base marks and all three bottom-code findings (kept cell and
     original photo position included). Opening the soft clips locks the working
     trace because the original transport state is no longer handable. A sign-off
     is produced only when the machine base stayed in place and all three findings
     come from one single previously legal tray pose; mixed-pose points, wrong or
     missing codes, missing sightings or beans outside the saved candidates never
     sign. Ordinary bean exclusion, saved-inspection reopening and downloads are
     unchanged.

Source coordinates are on the displayed-orientation RGB image. Use opaque, single
frame images of 8–4096 pixels per side, 4 million pixels and 14 MiB maximum, with up
to 320 measurable components in the crop. Use a pale matte tray and even lighting.
The reported lightness is weighted brightness in photo code values, suitable for
relative comparison under the same capture setup. Physical roast scales require
external calibration.
