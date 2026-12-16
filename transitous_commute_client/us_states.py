"""Explicit US state evidence in a free-text place name."""
import re

_STATE_NAMES = (
    "AL:Alabama|AK:Alaska|AZ:Arizona|AR:Arkansas|CA:California|CO:Colorado|"
    "CT:Connecticut|DE:Delaware|DC:District of Columbia|FL:Florida|GA:Georgia|"
    "HI:Hawaii|ID:Idaho|IL:Illinois|IN:Indiana|IA:Iowa|KS:Kansas|KY:Kentucky|"
    "LA:Louisiana|ME:Maine|MD:Maryland|MA:Massachusetts|MI:Michigan|MN:Minnesota|"
    "MS:Mississippi|MO:Missouri|MT:Montana|NE:Nebraska|NV:Nevada|NH:New Hampshire|"
    "NJ:New Jersey|NM:New Mexico|NY:New York|NC:North Carolina|ND:North Dakota|"
    "OH:Ohio|OK:Oklahoma|OR:Oregon|PA:Pennsylvania|RI:Rhode Island|SC:South Carolina|"
    "SD:South Dakota|TN:Tennessee|TX:Texas|UT:Utah|VT:Vermont|VA:Virginia|"
    "WA:Washington|WV:West Virginia|WI:Wisconsin|WY:Wyoming"
)
STATE_NAMES = dict(item.split(":") for item in _STATE_NAMES.split("|"))


def us_states(location: str) -> set[str]:
    """State suffixes, not city-name substrings or 'Washington County'."""
    found = set()
    for code, name in STATE_NAMES.items():
        # A comma permits case-insensitive state abbreviations; without one,
        # require uppercase so prose such as 'trips in Canada' is not Indiana.
        tail = r"(?=\s*(?:$|[,/;()+]|\d{5}\b))"
        if (re.search(r",\s*(?:" + code + "|" + name + ")" + tail, location, re.I)
                or re.search(r"\s" + code + tail, location)):
            found.add(code)
    return found
