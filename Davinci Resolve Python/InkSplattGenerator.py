"""
InkSplattGenerator

Generates animated ink splashes as a DaVinci Resolve Fusion ".setting" file.
Paste the result into the Fusion node editor (or drag the file onto it).

Author        : Patochun (Patrick M)
Mail          : ptkmgr@gmail.com
YT           : https://youtu.be/UTj_k62UpUI
Created       : 2024-04-20
Version       : 2.0
Compatibility : DaVinci Resolve v18+

Licence used : Creative Commons CC BY
Check licence here : https://creativecommons.org

Usage :
    python InkSplattGenerator.py [count] [frames] [options]

    count  => number of ink splashes, 8 to 128 give the best results
    frames => animation length; small values make splashes appear quickly

    python InkSplattGenerator.py --help    for every option
"""

import argparse
import random
import subprocess
import sys
from string import Template

# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------
DEFAULT_COUNT = 3
DEFAULT_FRAMES = 240
MIN_FRAMES = 30
DEFAULT_WIDTH = 3840
DEFAULT_HEIGHT = 2160
DEFAULT_OUTPUT = "output.setting"

# Splash placement: margin and start/end spread, as a fraction of the height.
# The X values are derived from the Y values with the aspect ratio so that
# margins are the same size in pixels on both axes.
Y_MARGIN = 0.30
Y_EXPAND = 0.008

# FastNoise randomisation ranges
SCALE_RANGE = (2.0, 3.0)
SEETHE_RANGE = (0.0, 10.0)
SEETHE_RATE_RANGE = (0.01, 0.05)
GRADIENT_START_RANGE = (0.50, 0.75)
GRADIENT_END = 1.0
# Contrast range near the centre and near the margins
CONTRAST_CENTER = (10.0, 20.0)
CONTRAST_EDGE = (1.0, 5.0)

# Offset animation (BezierSpline driving FastNoise.Offset)
OFFSET_START_VALUE = -5
OFFSET_END_VALUE = 10
STAGGER_RATIO = 0.10     # first splashes start around 10-20 % of the duration
END_RATIO = 0.70         # animation ends around 70 % of the duration
MAX_JITTER = 10          # random shift in frames of the middle and end keys

# Node editor layout
X_START = 150
Y_START = 0
X_SPACE = 100
Y_SPACE = 25

BACKGROUND_NAME = "PureWhite"
MULTIMERGE_NAME = "MultiMerging"
MEDIAOUT_NAME = "MediaOut1"

# ---------------------------------------------------------------------------
# Templates (Fusion Lua tables). ${xxx} are variables.
# Nodes are joined with "," by build_setting().
# ---------------------------------------------------------------------------
TEMPLATE_SETTING = Template("""{
	Tools = ordered() {
${nodes}
	},
	ActiveTool = "${active_tool}"
}
""")

TEMPLATE_FAST_NOISE = Template("""		${name} = FastNoise {
			NameSet = true,
			Inputs = {
				GlobalOut = Input { Value = ${global_out}, },
				Width = Input { Value = ${width}, },
				Height = Input { Value = ${height}, },
				UseFrameFormatSettings = Input { Value = 1, },
				Detail = Input { Value = 10, },
				Contrast = Input { Value = ${contrast}, },
				Brightness = Input { Value = -0.002, },
				XScale = Input { Value = ${scale}, },
				Seethe = Input { Value = ${seethe}, },
				SeetheRate = Input { Value = ${seethe_rate}, },
				Type = Input { Value = 1, },
				GradientType = Input { Value = 5, },
				Start = Input { Value = { ${start_x}, ${start_y} }, },
				End = Input { Value = { ${end_x}, ${end_y} }, },
				Gradient = Input {
					Value = Gradient {
						Colors = {
							[0] = { ${grad_start}, ${grad_start}, ${grad_start}, 1 },
							[1] = { ${grad_end}, ${grad_end}, ${grad_end}, 1 }
						}
					},
				},
				Offset = Input {
					SourceOp = "${offset_name}",
					Source = "Value",
				},
			},
			ViewInfo = OperatorInfo { Pos = { ${pos_x}, ${pos_y} } },
		}""")

TEMPLATE_BEZIER_SPLINE = Template("""		${name} = BezierSpline {
			SplineColor = { Red = ${red}, Green = ${green}, Blue = ${blue} },
			CtrlWZoom = false,
			KeyFrames = {
				[${start_frame}] = { ${start_value}, RH = { ${inter_frame}, ${end_value} }, Flags = { Linear = true } },
				[${end_frame}] = { ${end_value}, LH = { ${lh_frame}, ${end_value} } }
			}
		}""")

TEMPLATE_BACKGROUND = Template("""		${name} = Background {
			Inputs = {
				GlobalOut = Input { Value = ${global_out}, },
				Width = Input { Value = ${width}, },
				Height = Input { Value = ${height}, },
				UseFrameFormatSettings = Input { Value = 1, },
				TopLeftRed = Input { Value = 1, },
				TopLeftGreen = Input { Value = 1, },
				TopLeftBlue = Input { Value = 1, },
			},
			ViewInfo = OperatorInfo { Pos = { ${pos_x}, ${pos_y} } },
		}""")

TEMPLATE_MULTI_MERGE = Template("""		${name} = MultiMerge {
			Inputs = {
				LayerOrder = Input { Value = ScriptVal { {
					${layer_order}
				} }, },
				Background = Input {
					SourceOp = "${background_name}",
					Source = "Output",
				},
${layers}
			},
			ViewInfo = OperatorInfo { Pos = { ${pos_x}, ${pos_y} } },
		}""")

TEMPLATE_MULTI_MERGE_LAYER = Template("""				["Layer${index}.Foreground"] = Input {
					SourceOp = "${input_node}",
					Source = "Output",
				},
				["Layer${index}.ApplyMode"] = Input { Value = FuID { "Multiply" }, },
				LayerName${index} = Input { Value = "${input_node} Layer", }""")

TEMPLATE_MEDIA_OUT = Template("""		${name} = MediaOut {
			Inputs = {
				Index = Input { Value = "0", },
				Input = Input {
					SourceOp = "${source_node}",
					Source = "Output",
				},
			},
			ViewInfo = OperatorInfo { Pos = { ${pos_x}, ${pos_y} } },
		}""")


# ---------------------------------------------------------------------------
# Parameter generation (pure, testable)
# ---------------------------------------------------------------------------
def fmt(value):
    """Format a number for the Lua output: integers stay integers, floats get 4 decimals."""
    if isinstance(value, int):
        return str(value)
    return f"{value:.4f}"


def splash_name(number):
    return f"Ink_Splash_{number}"


def generate_noise_params(rng, aspect_ratio):
    """Random FastNoise parameters for one splash."""
    x_margin = Y_MARGIN / aspect_ratio
    x_expand = Y_EXPAND * aspect_ratio

    start_x = rng.uniform(x_margin, 1 - x_margin)
    start_y = rng.uniform(Y_MARGIN, 1 - Y_MARGIN)

    # Contrast depends on the distance from the centre: high near the centre,
    # low near the margins. proximity is normalised to 0 (centre) .. 1 (corner
    # of the allowed area).
    max_distance = (0.5 - x_margin) + (0.5 - Y_MARGIN)
    proximity = (abs(start_x - 0.5) + abs(start_y - 0.5)) / max_distance
    contrast_min = CONTRAST_CENTER[0] + (CONTRAST_EDGE[0] - CONTRAST_CENTER[0]) * proximity
    contrast_max = CONTRAST_CENTER[1] + (CONTRAST_EDGE[1] - CONTRAST_CENTER[1]) * proximity

    return {
        "contrast": rng.uniform(contrast_min, contrast_max),
        "scale": rng.uniform(*SCALE_RANGE),
        "seethe": rng.uniform(*SEETHE_RANGE),
        "seethe_rate": rng.uniform(*SEETHE_RATE_RANGE),
        "start_x": start_x,
        "start_y": start_y,
        "end_x": start_x + rng.uniform(-x_expand, x_expand),
        "end_y": start_y + rng.uniform(-Y_EXPAND, Y_EXPAND),
        "grad_start": rng.uniform(*GRADIENT_START_RANGE),
        "grad_end": GRADIENT_END,
    }


def generate_spline_frames(rng, number, count, frames):
    """
    Key frames of the Offset animation of splash `number` (1-based).

    Splashes start one after the other, spread over 0 .. ~20 % of the
    duration, and all end around 70 %. Always returns integers with
    0 <= start < inter < lh < end < frames.
    """
    stagger = frames * STAGGER_RATIO
    end_base = frames * END_RATIO
    jitter = min(MAX_JITTER, frames * 0.05)

    start = round(rng.uniform(stagger, 2 * stagger) * number / count)
    inter_base = (end_base + stagger) / 2
    inter = round(rng.uniform(inter_base - jitter, inter_base + jitter))
    end = round(rng.uniform(end_base - jitter, end_base + jitter))

    # Enforce ordering whatever the random draws
    start = max(0, start)
    inter = max(inter, start + 1)
    end = min(max(end, inter + 3), frames - 1)
    # Left handle of the end key, about a third of the way back to inter
    lh = end - max(1, round((end - inter) / 3))

    return {"start_frame": start, "inter_frame": inter, "lh_frame": lh, "end_frame": end}


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------
def render(template, **values):
    return template.substitute({k: fmt(v) if isinstance(v, (int, float)) else v
                                for k, v in values.items()})


def build_setting(count, frames, width=DEFAULT_WIDTH, height=DEFAULT_HEIGHT, rng=None):
    """Return the full Fusion .setting text for `count` splashes over `frames` frames."""
    if count < 1:
        raise ValueError("count must be at least 1")
    if frames < MIN_FRAMES:
        raise ValueError(f"frames must be at least {MIN_FRAMES}")
    rng = rng or random.Random()
    aspect_ratio = width / height
    global_out = frames - 1
    nodes = []

    # FastNoise + BezierSpline for each splash
    for number in range(1, count + 1):
        name = splash_name(number)
        offset_name = name + "_Offset"
        pos_y = Y_START + (number - 1) * Y_SPACE

        nodes.append(render(
            TEMPLATE_FAST_NOISE,
            name=name, offset_name=offset_name,
            global_out=global_out, width=width, height=height,
            pos_x=X_START, pos_y=pos_y,
            **generate_noise_params(rng, aspect_ratio),
        ))
        nodes.append(render(
            TEMPLATE_BEZIER_SPLINE,
            name=offset_name,
            red=rng.randint(20, 235), green=rng.randint(20, 235), blue=rng.randint(20, 235),
            start_value=OFFSET_START_VALUE, end_value=OFFSET_END_VALUE,
            **generate_spline_frames(rng, number, count, frames),
        ))

    last_y = Y_START + (count - 1) * Y_SPACE
    merge_x = X_START + X_SPACE

    # MultiMerge of every splash on the background
    layers = ",\n".join(
        render(TEMPLATE_MULTI_MERGE_LAYER, index=number, input_node=splash_name(number))
        for number in range(1, count + 1)
    )
    layer_order = ", ".join(f"[{i}] = {i + 1}" for i in range(count))
    nodes.append(render(
        TEMPLATE_MULTI_MERGE,
        name=MULTIMERGE_NAME, background_name=BACKGROUND_NAME,
        layer_order=layer_order, layers=layers,
        pos_x=merge_x, pos_y=last_y,
    ))

    nodes.append(render(
        TEMPLATE_BACKGROUND,
        name=BACKGROUND_NAME, global_out=global_out, width=width, height=height,
        pos_x=merge_x, pos_y=last_y + Y_SPACE,
    ))

    nodes.append(render(
        TEMPLATE_MEDIA_OUT,
        name=MEDIAOUT_NAME, source_node=MULTIMERGE_NAME,
        pos_x=merge_x + X_SPACE, pos_y=last_y,
    ))

    return TEMPLATE_SETTING.substitute(nodes=",\n".join(nodes), active_tool=MEDIAOUT_NAME)


# ---------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------
def copy_to_clipboard(text):
    """Copy text to the system clipboard. Returns True on success."""
    if sys.platform.startswith("win"):
        command = ["clip"]
    elif sys.platform == "darwin":
        command = ["pbcopy"]
    else:
        command = ["xclip", "-selection", "clipboard"]
    try:
        subprocess.run(command, input=text, text=True, check=True)
        return True
    except (OSError, subprocess.CalledProcessError):
        return False


def parse_args(argv=None):
    def positive_int(minimum):
        def check(value):
            number = int(value)
            if number < minimum:
                raise argparse.ArgumentTypeError(f"must be >= {minimum}")
            return number
        return check

    parser = argparse.ArgumentParser(
        description="Generate animated ink splashes for DaVinci Resolve Fusion.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("count", nargs="?", type=positive_int(1), default=DEFAULT_COUNT,
                        help="number of ink splashes (8 to 128 give the best results)")
    parser.add_argument("frames", nargs="?", type=positive_int(MIN_FRAMES), default=DEFAULT_FRAMES,
                        help="animation length in frames")
    parser.add_argument("-o", "--output", default=DEFAULT_OUTPUT, help="output .setting file")
    parser.add_argument("--width", type=positive_int(1), default=DEFAULT_WIDTH, help="frame width")
    parser.add_argument("--height", type=positive_int(1), default=DEFAULT_HEIGHT, help="frame height")
    parser.add_argument("--seed", type=int, help="random seed, to reproduce a result")
    parser.add_argument("-c", "--clipboard", action="store_true",
                        help="also copy the result to the clipboard (paste it in Fusion)")
    parser.add_argument("-v", "--verbose", action="store_true", help="print the generated text")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    rng = random.Random(args.seed)
    setting = build_setting(args.count, args.frames, args.width, args.height, rng)

    if args.verbose:
        print(setting)

    with open(args.output, "w", encoding="utf-8") as file:
        file.write(setting)
    print(f"{args.count} ink splash(es) over {args.frames} frames written to {args.output}")

    if args.clipboard:
        if copy_to_clipboard(setting):
            print("Copied to clipboard: paste it in the Fusion node editor.")
        else:
            print("Could not copy to clipboard.", file=sys.stderr)


if __name__ == "__main__":
    main()
