# CivicView — Copyright (c) 2026 Jeffrey De La Nuez. All rights reserved.
# Proprietary and confidential. See LICENSE at the repository root.

from fastapi import APIRouter, HTTPException, Query

from app.db import SessionLocal
from app.services import lifecycle_rosters
from app.services.geocode_service import GeocodeService
from app.services.congress_service import CongressService
from app.services import google_civic_service as google_civic

router = APIRouter()
geocode = GeocodeService()
congress = CongressService()


@router.get("/lookup")
async def lookup_address(
    address: str = Query(
        ...,
        description=(
            "U.S. address-or-place query. Accepts full street addresses "
            "(best accuracy), ZIP codes (5-digit or ZIP+4), city + state, "
            "or just a city / town name."
        ),
    ),
):
    """
    Resolve an address-or-place query to:
      • The congressional district (when the input is precise enough)
      • The state's Congress members
      • Which specific representative serves that district (when
        district is known)

    Loose inputs (ZIP-only, city-only, "Melbourne FL", etc.) go
    through Nominatim / OpenStreetMap as a fallback to the Census
    Geocoder. The response shape is the same in either case; clients
    should check `district` to know whether they got a precise match
    or just a state-level resolution.
    """
    result = await geocode.lookup_address(address)
    if not result:
        raise HTTPException(
            status_code=404,
            detail=(
                "Could not find that location. Try a full street address "
                "(e.g., '123 Main St, Springfield, IL 62701'), a ZIP code, "
                "or a city + state."
            ),
        )

    state_code = result.get("stateCode")
    district = result.get("district")

    if not state_code:
        raise HTTPException(status_code=404, detail="Could not determine the state for that location.")

    # Step 2: Get Congress members for the state
    members = await congress.get_members_by_state(state_code)
    # Nobody who has left office is anyone's current official
    # (2026-10-15), even before the roster refresh drops them.
    # A short session of its own, opened after the waits above and with no
    # await inside: see app.db.get_db.
    with SessionLocal() as db:
        departed = lifecycle_rosters.departed_ids(db)
    members, gone = lifecycle_rosters.filter_congress_members(members, departed)

    # Step 3: Find the specific district representative
    my_rep = None
    if district and district != "At-Large":
        try:
            district_num = int(district)
            my_rep = next(
                (m for m in members if m.get("chamber") == "House" and m.get("district") == district_num),
                None,
            )
        except (ValueError, TypeError):
            pass

    # At-large states have one representative for the whole state
    if district == "At-Large":
        house_members = [m for m in members if m.get("chamber") == "House"]
        if len(house_members) == 1:
            my_rep = house_members[0]

    # A district with nobody seated (death, resignation) is vacant: say
    # so, rather than leaving the representative out without a reason.
    representative_vacant = False
    if my_rep is None and district:
        vacant = await congress.get_house_vacancies(state_code, members)
        vacant = lifecycle_rosters.add_house_vacancies(vacant, gone, members)
        try:
            district_num = 0 if district == "At-Large" else int(district)
            representative_vacant = district_num in vacant
        except (ValueError, TypeError):
            pass

    # Senators always represent the full state
    my_senators = [m for m in members if m.get("chamber") == "Senate"]

    # Enrichment: resolve OCD-IDs for the address via the free Google
    # Divisions API (the Representatives API was retired 2025-04-30; this is
    # its supported successor for stable division join-keys). Fail-open —
    # returns [] when GOOGLE_CIVIC_API_KEY is unset or the call fails, so the
    # core federal/state lookup (Census + our own data) never depends on it.
    # OCD-IDs (e.g. ocd-division/country:us/state:fl/place:miami) are the join
    # keys for matching curated local-officials data and future local-tier
    # providers (Cicero / BallotReady).
    ocd_divisions = []
    try:
        div = await google_civic.fetch_divisions(address)
        ocd_divisions = (div or {}).get("divisions", []) or []
    except Exception:
        ocd_divisions = []

    return {
        "address": result["matchedAddress"],
        "coordinates": result["coordinates"],
        "stateCode": state_code,
        "stateFips": result.get("stateFips"),
        "district": district,
        "districtLabel": result.get("districtLabel"),
        # New: broader civic geography for state/local/ballot context
        "countyFips": result.get("countyFips"),
        "countyName": result.get("countyName"),
        "city": result.get("city"),
        "citySlug": result.get("citySlug"),
        "stateSenateDistrict": result.get("stateSenateDistrict"),
        "stateHouseDistrict": result.get("stateHouseDistrict"),
        "yourRepresentative": my_rep,
        "representativeVacant": representative_vacant,
        "yourSenators": my_senators,
        "allMembers": members,
        "ocdDivisions": ocd_divisions,
        "ocdLookupEnabled": google_civic.is_enabled(),
    }
