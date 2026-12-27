"""Colour palettes shared by shows and the operator panel."""

WHITE, WARM, AMBER, BLUE, ICE = "#ffffff", "#ffd6a0", "#ff7400", "#1155ff", "#44bfff"
CYAN, TEAL, PINK, MAGENTA, RED = "#00dddd", "#00d0a8", "#ff218c", "#ff00a8", "#ff1111"
VIOLET, LIME = "#8735ff", "#75ff00"


def _p(pars, heads, par_level, head_level):
    return {"par_colors": list(pars), "head_colors": list(heads),
            "par_level": par_level, "head_level": head_level}


PALETTES = {
    "Ice Blue": _p((ICE, BLUE, ICE, CYAN, BLUE, CYAN), (BLUE, ICE, BLUE, ICE), .68, .62),
    "Warm Amber": _p((WARM, AMBER, WARM, AMBER, WARM, AMBER), (WARM, WARM, AMBER, AMBER), .72, .66),
    "Pink Teal Split": _p((PINK, TEAL, PINK, TEAL, PINK, TEAL), (TEAL, PINK, TEAL, PINK), .78, .72),
    "Red Blue Split": _p((RED, BLUE, RED, BLUE, RED, BLUE), (BLUE, RED, BLUE, RED), .82, .74),
    "Violet Orange": _p((VIOLET, AMBER) * 3, (AMBER, VIOLET, AMBER, VIOLET), .72, .66),
    "Lime Magenta": _p((LIME, MAGENTA) * 3, (MAGENTA, LIME, MAGENTA, LIME), .76, .70),
    "Cyan White": _p((CYAN, WHITE) * 3, (CYAN, WHITE, CYAN, WHITE), .80, .72),
    "Deep Red": _p((RED,) * 6, (RED,) * 4, .38, .42),
}
