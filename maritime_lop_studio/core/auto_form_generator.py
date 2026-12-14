import re
from typing import Any, Dict, List, Optional, Tuple

from maritime_lop_studio.core.custom_form_builder import SIGNATURE_STYLES, STANDARD_RESERVATION_CLAUSE


# 20 Specialized IMO & Maritime LOP Blueprints (not in the original 68 built-in forms)
MARITIME_BLUEPRINTS: Dict[str, Dict[str, Any]] = {
    "pilot_transfer_defect": {
        "name": "Pilot Transfer Arrangement / Unsafe Pilot Boat Protest (SOLAS V/23)",
        "keywords": ["pilot ladder", "pilot boat", "pilot transfer", "boarding arrangement", "manrope", "hoa tiêu", "thang hoa tiêu", "v/23", "msc.572"],
        "group_num": 1,
        "title_en": "LETTER OF PROTEST — UNSAFE PILOT BOAT / PILOT TRANSFER INCIDENT (SOLAS REG. V/23)",
        "title_vn": "Kháng nghị tàu hoa tiêu mất an toàn hoặc hư hỏng thang hoa tiêu (SOLAS V/23 & MSC.572(110))",
        "issuer": "Master",
        "issuer_type": "Master (M/V)",
        "signature_style": SIGNATURE_STYLES[0],
        "meta_r3_left": "VOYAGE NO.:",
        "meta_r3_right": "VESSEL POSITION:",
        "body_text": (
            "Please be formally advised that on DD/MMM/YY at HH:MM hrs LT (DD/MMM/YY at HH:MM hrs UTC), while M/V ______________________ "
            "was at position ______________________ off ______________________ conducting pilot embarkation / disembarkation with pilot transfer "
            "arrangements rigged in full compliance with SOLAS Regulation V/23, IMO Resolution MSC.572(110), MSC.576(110), and MSC.1/Circ.1428/Rev.1, "
            "the following incident / irregularity occurred:\n\n"
            "[  ]  Pilot boat made hard contact with vessel's hull / damaged vessel's pilot ladder or accommodation ladder\n"
            "[  ]  Pilot boat failed to approach safely or operated at excessive speed / angle\n"
            "[  ]  Pilot boarding delayed due to unavailable or defective pilot launch\n"
            "[  ]  Unreasonable pilot objection despite compliant SOLAS Reg. V/23 rigging & valid certificates\n"
            "[  ]  Other pilot transfer issue: _____________________________________________\n\n"
            "Photographic evidence, rigging inspection records, and VDR / Deck Logbook entries have been duly preserved. "
            "I hold the Pilotage Authority / Pilot Boat Operators and all responsible parties fully liable for any ladder replacement/repair costs, "
            "delays, off-hire, and consequences. " + STANDARD_RESERVATION_CLAUSE
        ),
        "data_tables": [
            {
                "headers": ["Event / Item", "Time (LT)", "Details / Extent of Damage"],
                "rows": [
                    ["Pilot Ladder Rigged & Inspected", "HH:MM", "Compliant with SOLAS Reg. V/23 & MSC.576(110)"],
                    ["Incident / Contact / Delay", "HH:MM", ""],
                ],
            }
        ],
    },
    "grain_stability_trimming": {
        "name": "Bulk Grain Loading / Trimming / Stability Dispute (Int. Grain Code MSC.552(108))",
        "keywords": ["grain", "grain code", "heeling moment", "partially filled", "saucering", "bundling", "ngũ cốc", "ổn định hạt", "msc.552"],
        "group_num": 3,
        "title_en": "LETTER OF PROTEST — BULK GRAIN TRIMMING & STABILITY COMPLIANCE (INT. GRAIN CODE)",
        "title_vn": "Kháng nghị san gạt / ổn định hàng hạt rời theo Bộ luật Hàng hạt Quốc tế (Res. MSC.552(108))",
        "issuer": "Master",
        "issuer_type": "Master (M/V)",
        "signature_style": SIGNATURE_STYLES[0],
        "meta_r3_left": "CARGO & HOLD(S):",
        "meta_r3_right": "VESSEL POSITION:",
        "body_text": (
            "Please be formally advised that during / upon completion of loading bulk grain cargo of ______________________ "
            "onboard M/V ______________________ at ______________________ on DD/MMM/YY at HH:MM hrs LT, mandatory compliance with "
            "SOLAS Chapter VI Part C and the International Grain Code (as amended by IMO Resolution MSC.552(108)) has been impacted as follows:\n\n"
            "[  ]  Terminal / stevedores failed to trim ends and wings of filled compartment(s) Hold(s) No. ____________\n"
            "[  ]  Partially filled compartment(s) Hold(s) No. ____________ not trimmed level or secured (saucering / overstowing / strapping) as required\n"
            "[  ]  Actual grain Stowage Factor (______ ft³/MT) differs from declared figure, affecting grain heeling moments and intact stability\n"
            "[  ]  Loading plan revision required to meet IMO Grain Code angle of heel (<=12°), residual dynamic stability, and GM0 criteria\n\n"
            "Under mandatory SOLAS and International Grain Code safety rules, the vessel cannot sail until grain stability and trimming requirements "
            "are fully satisfied. All resulting delays, shifting, extra trimming/securing costs, and deadfreight shall be strictly for Charterers' "
            "and/or Shippers' account. " + STANDARD_RESERVATION_CLAUSE
        ),
        "data_tables": [
            {
                "headers": ["Hold No.", "Compartment Status", "Quantity (MT)", "Trimming / Securing Required"],
                "rows": [
                    ["", "Filled / Partly Filled", "", ""],
                    ["", "Filled / Partly Filled", "", ""],
                ],
            }
        ],
    },
    "cargo_fumigation_delay": {
        "name": "Cargo Fumigation Delay & Crew Safety (IMO MSC.1/Circ.1264)",
        "keywords": ["fumigation", "fumigate", "phosphine", "ph3", "gas free", "xông trùng", "khử trùng", "hóa chất"],
        "group_num": 3,
        "title_en": "LETTER OF PROTEST — CARGO FUMIGATION DELAY / SAFETY COMPLIANCE (MSC.1/CIRC.1264)",
        "title_vn": "Kháng nghị chậm xông trùng hàng hóa & đảm bảo an toàn khí độc PH3 (IMO MSC.1/Circ.1264)",
        "issuer": "Master",
        "issuer_type": "Master (M/V)",
        "signature_style": SIGNATURE_STYLES[0],
        "meta_r3_left": "CARGO & HOLD(S):",
        "meta_r3_right": "FUMIGANT / METHOD:",
        "body_text": (
            "Please be formally advised that upon completion of loading ______________________ onboard M/V ______________________ "
            "at ______________________ on DD/MMM/YY at HH:MM hrs LT, in-transit cargo fumigation operations have caused sailing delay "
            "and/or safety concerns pursuant to IMSBC Code and IMO MSC.1/Circ.1264 (Recommendations on the Safe Use of Pesticides in Ships):\n\n"
            "[  ]  Fumigation company arrived late / delayed completion of fumigant application in Hold(s) No. ____________\n"
            "[  ]  Fumigator-in-Charge failed to provide mandatory Fumigation Certificate, MSDS, gas detection instructions, or antidote/emergency guidance\n"
            "[  ]  Gas leakage detected in accommodation / passageways / adjacent spaces (PH3 reading: ______ ppm) requiring ventilation and re-sealing\n"
            "[  ]  Receiver / terminal delayed gas-freeing / clearance inspection prior to discharging\n\n"
            "All sailing delays, berth dues, detention, gas-freeing costs, and safety consequences arising from fumigation operations "
            "shall be strictly for Charterers' / Shippers' account. " + STANDARD_RESERVATION_CLAUSE
        ),
        "data_tables": [
            {
                "headers": ["Hold No.", "Fumigant & Dosage", "Sealed Time (LT)", "Gas Check / Remarks"],
                "rows": [
                    ["", "", "HH:MM", ""],
                    ["", "", "HH:MM", ""],
                ],
            }
        ],
    },
    "ballast_water_bwm": {
        "name": "Ballast Water Exchange Impossible / BWM Compliance (BWM Convention)",
        "keywords": ["ballast water", "bwms", "bwts", "bwm", "ballast exchange", "sediment", "nước dằn", "xử lý nước dằn"],
        "group_num": 4,
        "title_en": "LETTER OF PROTEST / NOTICE — BALLAST WATER MANAGEMENT / EXCHANGE (BWM CONVENTION)",
        "title_vn": "Thông báo / Kháng nghị không thể đổi nước dằn do thời tiết xấu hoặc hạn chế BWMS (BWM Convention)",
        "issuer": "Master",
        "issuer_type": "Master (M/V)",
        "signature_style": SIGNATURE_STYLES[0],
        "meta_r3_left": "VOYAGE NO.:",
        "meta_r3_right": "VESSEL POSITION:",
        "body_text": (
            "Please be formally advised that during the present voyage of M/V ______________________ at position ______________________ "
            "on DD/MMM/YY at HH:MM hrs UTC, ballast water management operations under the IMO BWM Convention (Regulation B-4 / D-2) "
            "were impacted by circumstances beyond the vessel's control:\n\n"
            "[  ]  Severe weather, heavy swell, or sea state rendered open-sea ballast water exchange unsafe for hull stability/stress (BWM Reg. B-4.4)\n"
            "[  ]  Challenging water quality (high turbidity / sediment / low salinity) at port of ______________________ prevented BWMS normal operation\n"
            "[  ]  Port / terminal failed to provide shore ballast reception or contingency measures, delaying de-ballasting and cargo loading\n"
            "[  ]  Flag Administration and Port State notified per IMO BWM.2/Circ.62 contingency guidance\n\n"
            "Full entries have been recorded in the Ballast Water Record Book and Deck Logbook. " + STANDARD_RESERVATION_CLAUSE
        ),
        "data_tables": [
            {
                "headers": ["Ballast Tank(s)", "Volume (m³)", "Condition / Reason", "Action Taken"],
                "rows": [
                    ["", "", "", ""],
                    ["", "", "", ""],
                ],
            }
        ],
    },
    "garbage_sludge_reception": {
        "name": "Port Reception Facility Unavailable — Garbage / Sludge (MARPOL Annex I / V)",
        "keywords": ["garbage", "sludge", "reception facility", "marpol annex v", "marpol annex i", "rác thải", "cặn dầu", "tiếp nhận rác"],
        "group_num": 1,
        "title_en": "LETTER OF PROTEST — INADEQUACY / UNAVAILABILITY OF PORT RECEPTION FACILITIES (MARPOL)",
        "title_vn": "Kháng nghị cảng thiếu phương tiện tiếp nhận rác thải / cặn dầu theo MARPOL Annex I & V",
        "issuer": "Master",
        "issuer_type": "Master (M/V)",
        "signature_style": SIGNATURE_STYLES[0],
        "meta_r3_left": "VOYAGE NO.:",
        "meta_r3_right": "WASTE CATEGORY:",
        "body_text": (
            "Please be formally advised that prior to arrival of M/V ______________________ at ______________________ on DD/MMM/YY at HH:MM hrs LT, "
            "advance Waste Notification was duly submitted via Agents in accordance with MARPOL Annex I (Reg. 38) / Annex V (Reg. 8) and IMO MEPC.1/Circ.834/Rev.1.\n\n"
            "However, adequate port reception facilities were not provided or caused undue delay:\n"
            "[  ]  No shore reception facility available for MARPOL Annex V Garbage / Cargo Residues (HME / Non-HME)\n"
            "[  ]  No shore reception facility available for MARPOL Annex I Oil Sludge / Bilge Water\n"
            "[  ]  Reception barge / truck arrived excessively late or refused scheduled disposal\n"
            "[  ]  Excessive / unreasonable charges or failure to issue official Waste Delivery Receipt\n\n"
            "An official IMO Alleged Inadequacy of Port Reception Facilities Report will be submitted to Flag State and IMO GISIS as required. "
            + STANDARD_RESERVATION_CLAUSE
        ),
        "data_tables": [
            {
                "headers": ["MARPOL Annex / Waste Type", "Requested Qty (m³)", "Discharged Qty (m³)", "Remarks"],
                "rows": [
                    ["Annex V — Garbage / Hold Washings", "", "", ""],
                    ["Annex I — Sludge / Bilge Water", "", "", ""],
                ],
            }
        ],
    },
    "cii_eexi_speed_dispute": {
        "name": "CII / EEXI / EU ETS Speed & Emissions Dispute (MARPOL Annex VI Reg. 26–28)",
        "keywords": ["cii", "eexi", "eu ets", "fueleu", "seemp", "carbon", "emission", "slow steam", "phát thải", "tốc độ cii"],
        "group_num": 4,
        "title_en": "LETTER OF PROTEST — CII / EEXI / EMISSIONS & VOYAGE ORDERS (MARPOL ANNEX VI)",
        "title_vn": "Kháng nghị tranh chấp tốc độ / lệnh điều động ảnh hưởng xếp hạng CII / EEXI (MARPOL Annex VI)",
        "issuer": "Master",
        "issuer_type": "Master (M/V)",
        "signature_style": SIGNATURE_STYLES[0],
        "meta_r3_left": "VOYAGE NO.:",
        "meta_r3_right": "VESSEL POSITION:",
        "body_text": (
            "Please be formally advised that during the voyage of M/V ______________________ at position ______________________ "
            "on DD/MMM/YY at HH:MM hrs UTC, Charterers' voyage instructions and/or port stays adversely affect the vessel's "
            "Carbon Intensity Indicator (CII) rating, EEXI Shaft Power Limitation (SHaPoLi), and SEEMP compliance under "
            "MARPOL Annex VI Regulations 23–28 (Resolutions MEPC.400(83) & MEPC.401(83)):\n\n"
            "[  ]  Prolonged idling / drifting / anchorage stay ordered by Charterers increasing non-distance CO2 emissions\n"
            "[  ]  Ordered speed exceeds EEXI power limitation or optimal CII speed profile\n"
            "[  ]  Unjustified speed/consumption deduction claimed despite Charterers' slow-steaming or weather routing orders\n"
            "[  ]  Off-spec / high-carbon bunker fuel supplied affecting DCS, CII, EU ETS, or FuelEU Maritime intensity\n\n"
            "Complete DCS fuel consumption, distance, and weather logs are maintained onboard. " + STANDARD_RESERVATION_CLAUSE
        ),
        "data_tables": [],
    },
    "biofuel_fame_bunker": {
        "name": "Biofuel / FAME / Alternative Fuel Bunker Discrepancy (ISO 8217:2024)",
        "keywords": ["biofuel", "fame", "methanol", "lng", "b24", "b30", "iso 8217:2024", "nhiên liệu sinh học", "dầu sinh học"],
        "group_num": 5,
        "title_en": "LETTER OF PROTEST — BIOFUEL / FAME / ISO 8217:2024 BUNKER DISCREPANCY",
        "title_vn": "Kháng nghị chất lượng / chứng thư nhiên liệu sinh học Biofuel / FAME theo ISO 8217:2024",
        "issuer": "Master & Chief Engineer",
        "issuer_type": "Master (M/V)",
        "signature_style": SIGNATURE_STYLES[1],
        "meta_r3_left": "BARGE & FUEL GRADE:",
        "meta_r3_right": "BDN NO.:",
        "body_text": (
            "Reference is made to the delivery of ____________ MT of ______________________ (Biofuel / FAME blend) onboard "
            "M/V ______________________ at ______________________ on DD/MMM/YY at HH:MM hrs LT under BDN No. ____________.\n\n"
            "We sign the Bunker Delivery Note under protest due to the following ISO 8217:2024 and MARPOL Annex VI Reg. 18 non-compliance:\n"
            "[  ]  Missing Proof of Sustainability (PoS) / ISCC certificate or missing FAME % blend declaration on BDN\n"
            "[  ]  FAME content exceeds ordered limit / engine maker limit (______ % v/v) or oxidation stability / cold flow out of spec\n"
            "[  ]  Declared flashpoint missing or below 60°C (SOLAS Ch. II-2 Reg. 4) or suspected microbial / water contamination\n"
            "[  ]  Fuel segregated in Tank(s) ________________ pending accredited ISO 8217:2024 & sustainability verification\n\n"
            + STANDARD_RESERVATION_CLAUSE
        ),
        "data_tables": [
            {
                "headers": ["Parameter", "Ordered Spec (ISO 8217:2024)", "BDN / Observed", "Remarks"],
                "rows": [
                    ["Bio-Blend / FAME (%)", "", "", ""],
                    ["Sulphur (% m/m) / Flashpoint (°C)", "", "", ""],
                ],
            }
        ],
    },
    "stowaway_isps_breach": {
        "name": "Stowaway / Port Security Breach / Gangway Watch (ISPS Code)",
        "keywords": ["stowaway", "isps", "security", "gangway", "unauthorized", "trespass", "người trốn tàu", "an ninh cảng"],
        "group_num": 1,
        "title_en": "LETTER OF PROTEST — PORT SECURITY BREACH / STOWAWAY RISK (ISPS CODE)",
        "title_vn": "Kháng nghị vi phạm an ninh cảng / nguy cơ người trốn theo tàu (Bộ luật ISPS)",
        "issuer": "Master",
        "issuer_type": "Master (M/V)",
        "signature_style": SIGNATURE_STYLES[0],
        "meta_r3_left": "VOYAGE NO.:",
        "meta_r3_right": "SECURITY LEVEL:",
        "body_text": (
            "Please be urgently advised that while M/V ______________________ was at ______________________ on DD/MMM/YY at HH:MM hrs LT "
            "(ISPS Security Level ______), serious port facility security deficiencies were observed contrary to SOLAS Chapter XI-2 and the ISPS Code:\n\n"
            "[  ]  Unauthorized person(s) entered port perimeter / quay alongside vessel without ID check or escort\n"
            "[  ]  Port Facility Security Officer (PFSO) failed to maintain adequate quay access control, lighting, or waterside patrol\n"
            "[  ]  Shore workers / visitors refused mandatory gangway ID verification, bag search, or visitor log sign-in\n"
            "[  ]  Suspected stowaway / attempted unauthorized boarding detected at HH:MM hrs LT (Location: ______________________)\n\n"
            "Immediate stowaway search and enhanced security watch have been implemented by ship's crew. "
            "Owners hold the Port Facility, Terminal, and all responsible parties strictly liable for any stowaway repatriation costs, "
            "fines, security guards, delays, and consequences. " + STANDARD_RESERVATION_CLAUSE
        ),
        "data_tables": [],
    },
    "anchor_fouled_obstruction": {
        "name": "Anchor Dragging / Fouled Anchor / Underwater Obstruction at Anchorage",
        "keywords": ["anchor", "fouled", "dragging", "cable", "obstruction", "anchorage", "mất neo", "vướng neo", "trôi neo"],
        "group_num": 1,
        "title_en": "LETTER OF PROTEST — FOULED ANCHOR / UNDERWATER OBSTRUCTION AT ANCHORAGE",
        "title_vn": "Kháng nghị vướng neo / vật cản ngầm hoặc nền đáy mất an toàn tại khu neo",
        "issuer": "Master",
        "issuer_type": "Master (M/V)",
        "signature_style": SIGNATURE_STYLES[0],
        "meta_r3_left": "VOYAGE NO.:",
        "meta_r3_right": "VESSEL POSITION:",
        "body_text": (
            "Please be formally advised that while M/V ______________________ was anchored at the designated anchorage of ______________________ "
            "at position ______________________ on DD/MMM/YY at HH:MM hrs LT ([  ] Port Anchor  [  ] Starboard Anchor; ______ shackles in water), "
            "the vessel encountered an uncharted hazard / unsafe anchorage condition:\n\n"
            "[  ]  Vessel's anchor / chain became fouled on uncharted underwater obstruction / derelict cable / debris\n"
            "[  ]  Poor holding ground / excessive congestion / close-anchored vessels causing unsafe swinging circle\n"
            "[  ]  Diving inspection / salvage tug / crane barge assistance required to clear fouled anchor\n"
            "[  ]  Vessel compelled to heave up and shift to safe anchorage to protect hull, windlass, and navigation safety\n\n"
            "All shifting costs, diving/tug expenses, equipment repairs, and delays shall be strictly for responsible parties' account. "
            + STANDARD_RESERVATION_CLAUSE
        ),
        "data_tables": [],
    },
    "shore_crane_breakdown": {
        "name": "Shore Crane / Grab / Ship-Loader Breakdown",
        "keywords": ["shore crane", "ship loader", "shiploader", "conveyor", "hopper", "breakdown", "cẩu bờ", "hỏng cẩu bờ", "băng tải"],
        "group_num": 2,
        "title_en": "LETTER OF PROTEST — SHORE CRANE / SHIP-LOADER / TERMINAL EQUIPMENT BREAKDOWN",
        "title_vn": "Kháng nghị hỏng cẩu bờ / cần rót hàng / băng tải làm gián đoạn làm hàng",
        "issuer": "Master",
        "issuer_type": "Master (M/V)",
        "signature_style": SIGNATURE_STYLES[0],
        "meta_r3_left": "CARGO & HOLD(S):",
        "meta_r3_right": "OPERATION:",
        "body_text": (
            "Please be formally advised that during cargo operations onboard M/V ______________________ at ______________________ "
            "on DD/MMM/YY, cargo work was suspended / severely reduced due to breakdown of terminal shore equipment:\n\n"
            "[  ]  Shore crane(s) / ship-loader / unloader mechanical or electrical breakdown (Unit No.: ______________)\n"
            "[  ]  Shore conveyor belt / hopper / weighbridge / grab failure\n"
            "[  ]  Terminal power outage or failure to supply replacement shore equipment promptly\n\n"
            "The vessel remained fully ready in all respects to continue operations without interruption. "
            "All time lost shall count fully as laytime / demurrage / detention. " + STANDARD_RESERVATION_CLAUSE
        ),
        "data_tables": [
            {
                "headers": ["Date", "Equipment / Hold", "Stopped (LT)", "Resumed (LT)", "Remarks"],
                "rows": [
                    ["DD/MMM/YY", "", "HH:MM", "HH:MM", ""],
                    ["DD/MMM/YY", "", "HH:MM", "HH:MM", ""],
                ],
            }
        ],
    },
    "cargo_dust_environmental": {
        "name": "Cargo Dust / Environmental / Noise Restriction Stoppage",
        "keywords": ["dust", "environmental", "noise", "curfew", "pollution", "bụi hàng", "môi trường", "tiếng ồn"],
        "group_num": 2,
        "title_en": "LETTER OF PROTEST — CARGO DUST / ENVIRONMENTAL / PORT CURFEW STOPPAGE",
        "title_vn": "Kháng nghị dừng làm hàng do bụi hàng, quy định môi trường hoặc giờ giới nghiêm cảng",
        "issuer": "Master",
        "issuer_type": "Master (M/V)",
        "signature_style": SIGNATURE_STYLES[0],
        "meta_r3_left": "CARGO & HOLD(S):",
        "meta_r3_right": "STOPPAGE PERIOD:",
        "body_text": (
            "Please be formally advised that on DD/MMM/YY from HH:MM hrs LT to HH:MM hrs LT at ______________________ "
            "cargo operations onboard M/V ______________________ were halted or restricted due to environmental / dust / local port regulations "
            "entirely outside the vessel's control:\n\n"
            "[  ]  Excessive cargo dust generated by shipper's cargo or terminal's lack of dust-suppression equipment\n"
            "[  ]  Port / environmental authority ordered stoppage due to wind-blown dust or air quality limits\n"
            "[  ]  Local night curfew / noise restriction imposed by port or municipal authorities\n\n"
            "Vessel, Master, and Owners disclaim all liability for any environmental fines, cleaning expenses, or cargo delays. "
            + STANDARD_RESERVATION_CLAUSE
        ),
        "data_tables": [],
    },
    "hatch_cover_ut_hose_test": {
        "name": "Hatch Cover Ultrasonic (UT) / Hose Test Dispute",
        "keywords": ["ultrasonic", "ut test", "hose test", "weathertight", "hatch cover", "siêu âm nắp hầm", "thử kín nước"],
        "group_num": 1,
        "title_en": "LETTER OF PROTEST — HATCH COVER WEATHERTIGHTNESS / ULTRASONIC TEST DISPUTE",
        "title_vn": "Kháng nghị tranh chấp kiểm tra kín nước / siêu âm (UT) nắp hầm hàng",
        "issuer": "Master",
        "issuer_type": "Master (M/V)",
        "signature_style": SIGNATURE_STYLES[0],
        "meta_r3_left": "HOLD(S) TESTED:",
        "meta_r3_right": "TEST METHOD:",
        "body_text": (
            "Please be formally advised that on DD/MMM/YY at HH:MM hrs LT onboard M/V ______________________ at ______________________, "
            "hatch cover weathertightness testing ([  ] Ultrasonic Test (UT)  [  ] Hose Test  [  ] Chalk Test) was conducted by ______________________.\n\n"
            "[  ]  Surveyor's ultrasonic equipment lacked valid calibration certificate or Class-approved operator certification\n"
            "[  ]  Alleged minor readings were taken under improper ambient noise / wind conditions or without joint verification\n"
            "[  ]  Unreasonable demand for re-testing / marine tape application despite all hatch covers passing visual, rubber packing, and drain channel checks\n\n"
            "We invite an immediate joint verification with a Class / P&I accredited surveyor. Any additional sealing or tape applied "
            "is strictly without admission of unseaworthiness. " + STANDARD_RESERVATION_CLAUSE
        ),
        "data_tables": [],
    },
    "shore_lifting_gear_unsafe": {
        "name": "Defective Shore Lifting Gear / Slings / Spreaders (SOLAS II-1/3-13)",
        "keywords": ["sling", "spreader", "shackle", "lifting gear", "loose gear", "cáp cẩu bờ", "dụng cụ nâng", "3-13"],
        "group_num": 2,
        "title_en": "LETTER OF PROTEST — UNSAFE SHORE LIFTING GEAR / LOOSE GEAR (SOLAS II-1/3-13)",
        "title_vn": "Kháng nghị thiết bị nâng / cáp mã ní bờ không đạt chuẩn an toàn (SOLAS Reg. II-1/3-13)",
        "issuer": "Master",
        "issuer_type": "Master (M/V)",
        "signature_style": SIGNATURE_STYLES[0],
        "meta_r3_left": "CARGO & HOLD(S):",
        "meta_r3_right": "DEFECTIVE GEAR:",
        "body_text": (
            "Please be urgently advised that on DD/MMM/YY at HH:MM hrs LT onboard M/V ______________________ at ______________________, "
            "shore stevedores attempted to use defective or uncertified lifting gear / loose gear contrary to SOLAS Reg. II-1/3-13, "
            "IMO MSC.1/Circ.1663, and shipboard safety regulations:\n\n"
            "[  ]  Frayed, kinked, or damaged wire slings / webbing slings / chain hooks\n"
            "[  ]  Missing valid SWL markings or expired test certificates on shore grabs, spreaders, or shackles\n"
            "[  ]  Improper rigging / overloading posing imminent hazard to personnel, ship's cranes, and cargo\n\n"
            "Cargo work on affected gear has been suspended until certified, safe replacement gear is supplied. "
            "All resulting delays and costs shall be strictly for Stevedores' / Charterers' account. " + STANDARD_RESERVATION_CLAUSE
        ),
        "data_tables": [],
    },
    "repeated_berth_shifting": {
        "name": "Repeated Berth Shifting / Warping at Charterers' Orders",
        "keywords": ["shift", "shifting", "warping", "berth shift", "chuyển cầu", "dời cầu", "kéo dây"],
        "group_num": 2,
        "title_en": "LETTER OF PROTEST — REPEATED BERTH SHIFTING / WARPING EXPENSES & DELAY",
        "title_vn": "Kháng nghị dời cầu / chuyển cầu nhiều lần theo lệnh Người thuê tàu hoặc Cảng",
        "issuer": "Master",
        "issuer_type": "Master (M/V)",
        "signature_style": SIGNATURE_STYLES[0],
        "meta_r3_left": "VOYAGE NO.:",
        "meta_r3_right": "FROM / TO BERTH:",
        "body_text": (
            "Please be formally advised that M/V ______________________ was ordered to shift / warp from ______________________ "
            "to ______________________ on DD/MMM/YY from HH:MM hrs LT to HH:MM hrs LT for Charterers' / Terminal's convenience:\n\n"
            "[  ]  Shifting ordered due to terminal operational scheduling, berth priority, or shore equipment reach\n"
            "[  ]  Extra pilotage, tugboats, boatmen, mooring crew overtime, and bunker fuel consumed during shifting\n"
            "[  ]  Cargo operations interrupted during shifting and unberthing / re-berthing manoeuvres\n\n"
            "All shifting time shall count in full as laytime / on-hire, and all extra port charges, pilot/tug fees, and bunker "
            "consumptions shall be strictly for Charterers' / Terminal's account. " + STANDARD_RESERVATION_CLAUSE
        ),
        "data_tables": [
            {
                "headers": ["Shift Stage", "Date", "Time (LT)", "Bunkers / Remarks"],
                "rows": [
                    ["All Cast Off / Commenced Shifting", "DD/MMM/YY", "HH:MM", ""],
                    ["All Fast New Berth", "DD/MMM/YY", "HH:MM", ""],
                ],
            }
        ],
    },
    "air_draft_clearance": {
        "name": "Air Draft / Bridge Clearance / Shore Loader Outreach Restriction",
        "keywords": ["air draft", "air draught", "bridge clearance", "outreach", "tĩnh không", "chiều cao thông thuyền"],
        "group_num": 1,
        "title_en": "LETTER OF PROTEST — AIR DRAFT / BRIDGE CLEARANCE / LOADER HEIGHT RESTRICTION",
        "title_vn": "Kháng nghị hạn chế chiều cao tĩnh không (Air Draft) hoặc tầm vươn thiết bị bờ",
        "issuer": "Master",
        "issuer_type": "Master (M/V)",
        "signature_style": SIGNATURE_STYLES[0],
        "meta_r3_left": "VOYAGE NO.:",
        "meta_r3_right": "VESSEL AIR DRAFT:",
        "body_text": (
            "Please be formally advised that at ______________________ on DD/MMM/YY at HH:MM hrs LT, M/V ______________________ "
            "encountered an air draft / vertical clearance restriction affecting safe berthing, transit, or cargo operations:\n\n"
            "[  ]  Actual bridge / overhead cable / ship-loader clearance (______ m) is less than declared prior to arrival\n"
            "[  ]  Vessel required to take additional ballast / wait for low tide to achieve safe air draft clearance\n"
            "[  ]  Hatch coaming / crane jib height obstructed by terminal loader boom requiring non-standard sequence\n\n"
            "All resulting tidal delays, extra ballasting/de-ballasting time, and berth shifting costs shall be for Charterers' account. "
            + STANDARD_RESERVATION_CLAUSE
        ),
        "data_tables": [],
    },
    "crew_medical_quarantine": {
        "name": "Crew Change / Medical / Quarantine / Immigration Delay (MLC 2006)",
        "keywords": ["crew change", "medical", "quarantine", "immigration", "mlc", "thay thuyền viên", "y tế", "nhập cảnh"],
        "group_num": 1,
        "title_en": "LETTER OF PROTEST — DELAY IN CREW MEDICAL ASSISTANCE / IMMIGRATION / FORMALITIES",
        "title_vn": "Kháng nghị chậm trễ hỗ trợ y tế thuyền viên, kiểm dịch hoặc thủ tục nhập cảnh (MLC 2006)",
        "issuer": "Master",
        "issuer_type": "Master (M/V)",
        "signature_style": SIGNATURE_STYLES[0],
        "meta_r3_left": "VOYAGE NO.:",
        "meta_r3_right": "VESSEL POSITION:",
        "body_text": (
            "Please be formally advised that M/V ______________________ at ______________________ (position ______________________) "
            "on DD/MMM/YY at HH:MM hrs LT has experienced unreasonable delay in essential crew welfare / port clearance formalities "
            "contrary to MLC 2006 and FAL Convention facilitation standards:\n\n"
            "[  ]  Delay in providing urgent shore medical attendance / disembarkation for sick or injured crew member\n"
            "[  ]  Delay in immigration / customs clearance or shore launch for scheduled crew sign-on / sign-off\n"
            "[  ]  Delay in granting Free Pratique / quarantine inspection despite valid Maritime Declaration of Health\n\n"
            + STANDARD_RESERVATION_CLAUSE
        ),
        "data_tables": [],
    },
    "bunker_hose_leak_pollution": {
        "name": "Bunker Hose Leak / Defective Barge Manifold / Pollution Risk (MARPOL Annex I)",
        "keywords": ["bunker hose", "hose leak", "manifold", "barge equipment", "bục ống dầu", "rò rỉ ống dầu"],
        "group_num": 5,
        "title_en": "LETTER OF PROTEST — DEFECTIVE BUNKER BARGE HOSE / MANIFOLD LEAKAGE",
        "title_vn": "Kháng nghị hỏng ống nhận dầu / rò rỉ mặt bích sà lan gây nguy cơ ô nhiễm dầu",
        "issuer": "Master & Chief Engineer",
        "issuer_type": "Master (M/V)",
        "signature_style": SIGNATURE_STYLES[1],
        "meta_r3_left": "BUNKER BARGE:",
        "meta_r3_right": "INCIDENT TIME:",
        "body_text": (
            "Please be urgently advised that during bunkering operations with Bunker Barge ______________________ onboard "
            "M/V ______________________ at ______________________ on DD/MMM/YY at HH:MM hrs LT, pumping was stopped immediately "
            "due to defective barge equipment / oil leakage:\n\n"
            "[  ]  Barge bunker hose leaked / ruptured / lacked valid pressure test certificate\n"
            "[  ]  Defective barge manifold flange, bolts, gasket, or pressure gauge causing fuel spray / leakage\n"
            "[  ]  Barge crew failed to maintain proper hose slack / crane tending or failed to respond promptly to stop signal\n\n"
            "Immediate SOPEP containment measures were deployed by the vessel. We hold the Bunker Barge, her Master, and Suppliers "
            "fully liable for all cleanup costs, regulatory fines, delays, and damages. " + STANDARD_RESERVATION_CLAUSE
        ),
        "data_tables": [],
    },
    "psc_unreasonable_delay": {
        "name": "Port State Control (PSC) / Local Authority Inspection Delay",
        "keywords": ["psc", "port state control", "inspector", "detention", "kiểm tra psc", "cảng vụ"],
        "group_num": 3,
        "title_en": "LETTER OF PROTEST — DELAY ARISING FROM PORT / AUTHORITY INSPECTION",
        "title_vn": "Kháng nghị ghi nhận sự việc & chậm trễ trong quá trình kiểm tra của Chính quyền cảng / PSC",
        "issuer": "Master",
        "issuer_type": "Master (M/V)",
        "signature_style": SIGNATURE_STYLES[0],
        "meta_r3_left": "VOYAGE NO.:",
        "meta_r3_right": "INSPECTION REF:",
        "body_text": (
            "Please be formally advised that on DD/MMM/YY from HH:MM hrs LT to HH:MM hrs LT onboard M/V ______________________ "
            "at ______________________, an inspection was carried out by ______________________ causing interruption / delay:\n\n"
            "[  ]  All statutory SOLAS, MARPOL, MLC, and Class certificates were valid and vessel fully compliant\n"
            "[  ]  Disputed deficiency / observation recorded without due regard to Flag State / Class verification\n"
            "[  ]  Delay in re-inspection / release clearance despite prompt corrective action and documentary proof\n\n"
            "Flag Administration, Classification Society, and Owners / P&I Club have been duly notified. " + STANDARD_RESERVATION_CLAUSE
        ),
        "data_tables": [],
    },
    "ice_cyclone_refuge": {
        "name": "Ice / Tropical Cyclone — Notice of Deviation / Port of Refuge (ISM / SOLAS)",
        "keywords": ["cyclone", "typhoon", "hurricane", "ice", "port of refuge", "bão", "lánh bão", "băng"],
        "group_num": 4,
        "title_en": "NOTICE & LETTER OF PROTEST — WEATHER DEVIATION / PORT OF REFUGE (SOLAS V/34-1)",
        "title_vn": "Thông báo & Kháng nghị chệch tuyến tránh bão / băng hoặc vào cảng lánh nạn (ISM & SOLAS V/34-1)",
        "issuer": "Master",
        "issuer_type": "Master (M/V)",
        "signature_style": SIGNATURE_STYLES[0],
        "meta_r3_left": "VOYAGE NO.:",
        "meta_r3_right": "VESSEL POSITION:",
        "body_text": (
            "Please be urgently advised that on DD/MMM/YY at HH:MM hrs UTC, while M/V ______________________ was at position "
            "______________________ en route from ______________________ to ______________________, severe meteorological / ice hazards "
            "threatened the safety of vessel, crew, and cargo:\n\n"
            "[  ]  Tropical cyclone / typhoon / severe storm system (Name / Forecast: ______________________) along intended track\n"
            "[  ]  Dangerous sea ice / icebergs exceeding vessel's safe ice navigation limits\n"
            "[  ]  In exercise of Master's overriding authority under ISM Code Sec. 5.2 & SOLAS Reg. V/34-1, vessel altered course / proceeded to shelter at ______________________\n\n"
            "Regular weather reports and Deck Logbook abstracts are maintained onboard. " + STANDARD_RESERVATION_CLAUSE
        ),
        "data_tables": [],
    },
    "shore_cyber_it_outage": {
        "name": "Shore Terminal Cyber / IT System Outage Delaying Cargo or Documents",
        "keywords": ["cyber", "it outage", "system down", "customs system", "edi", "mất mạng cảng", "lỗi hệ thống"],
        "group_num": 3,
        "title_en": "LETTER OF PROTEST — TERMINAL / CUSTOMS IT OR CYBER OUTAGE DELAY",
        "title_vn": "Kháng nghị sự cố mạng / hệ thống CNTT của cảng hoặc hải quan làm chậm làm hàng / chứng từ",
        "issuer": "Master",
        "issuer_type": "Master (M/V)",
        "signature_style": SIGNATURE_STYLES[0],
        "meta_r3_left": "VOYAGE NO.:",
        "meta_r3_right": "OUTAGE PERIOD:",
        "body_text": (
            "Please be formally advised that on DD/MMM/YY from HH:MM hrs LT to HH:MM hrs LT at ______________________, "
            "cargo operations and/or vessel clearance of M/V ______________________ were delayed due to a shore-side IT / cyber system outage "
            "(IMO Resolution MSC.428(98) cyber risk context) entirely outside the vessel's control:\n\n"
            "[  ]  Terminal operating system / weighbridge / gate computer outage halted cargo movement\n"
            "[  ]  Customs / Port Authority electronic clearance system (EDI / Single Window) unavailable\n"
            "[  ]  Delay in electronic issuance of Bills of Lading, Manifest, or Port Clearance\n\n"
            "All resulting time lost, berth occupancy dues, demurrage, and detention shall be strictly for Charterers' / Terminal's account. "
            + STANDARD_RESERVATION_CLAUSE
        ),
        "data_tables": [],
    },
    "ship_crane_wire_damage": {
        "name": "Damage to Ship's Crane / Crane Wire Rope by Stevedore Negligence (SOLAS II-1/3-13)",
        "keywords": [
            "crane wire", "wire rope", "hoisting wire", "luffing wire", "topping wire", "ship's crane",
            "ship crane", "vessel crane", "crane damage", "crane block", "crane jib", "crane boom",
            "limit switch", "crane operator", "cẩu tàu", "hỏng cẩu tàu", "hư cẩu tàu", "cáp cẩu",
            "đứt cáp cẩu", "làm hỏng cẩu", "hỏng crane", "hư crane", "bất cẩn", "careless crane",
            "stevedore crane", "công nhân bờ dùng cẩu"
        ],
        "group_num": 2,
        "title_en": "LETTER OF PROTEST — DAMAGE TO SHIP'S CRANE / CRANE WIRE DUE TO STEVEDORE NEGLIGENCE",
        "title_vn": "Kháng nghị công nhân bờ vận hành cẩu tàu bất cẩn làm hư hỏng cáp cẩu / thiết bị cẩu tàu (SOLAS II-1/3-13)",
        "issuer": "Master",
        "issuer_type": "Master (M/V)",
        "signature_style": SIGNATURE_STYLES[0],
        "meta_r3_left": "CRANE / HOLD NO.:",
        "meta_r3_right": "NOTIFIED <= 24 HRS:",
        "body_text": (
            "Please be formally advised that on DD/MMM/YY at HH:MM hrs LT (DD/MMM/YY at HH:MM hrs UTC), "
            "during cargo operations onboard M/V ______________________ at ______________________ (position ______________________), "
            "shore crane operator(s) / stevedores negligently operated Ship's Crane No. ______ contrary to the vessel's "
            "prior signed Notice Regarding Safe Operation of Ship's Cranes, SOLAS Reg. II-1/3-13, and IMO MSC.1/Circ.1663, "
            "causing serious damage to the crane wire rope / lifting gear as follows:\n\n"
            "[  ]  Hoisting / luffing / topping wire rope kinked, crushed, stranded, or parted due to improper handling\n"
            "[  ]  Lateral dragging of cargo / grab, shock loading, or hoisting with wires out of vertical alignment\n"
            "[  ]  Contact with hatch coaming, hold structure, or shore equipment / exceeding Safe Working Load (SWL)\n"
            "[  ]  Crane No. ______ immediately taken out of service for safety; Class / competent technician inspection required\n"
            "[  ]  Supporting evidence preserved (Photographs, Witness Statements, Deck Logbook Extract & Crane Certificates)\n\n"
            "Prior to cargo operations, all ship's cranes were in full working order with valid statutory test certificates and "
            "Register of Lifting Appliances. You are hereby invited to appoint your representative / surveyor to attend an "
            "immediate joint damage inspection prior to departure. I hold Stevedores, Terminal, and/or Charterers strictly and "
            "fully liable for all spare wire rope replacement costs, shore technician and repair charges, Classification Society "
            "survey fees, crane downtime, laytime / off-hire protection, detention, and all resulting consequences. "
            + STANDARD_RESERVATION_CLAUSE
        ),
        "data_tables": [
            {
                "headers": ["Crane No. & Component", "Time (LT)", "Nature & Extent of Damage", "Action / Repair Required"],
                "rows": [
                    ["Crane No. ___ — Hoisting / Luffing Wire", "HH:MM", "", "Out of service — Wire replacement & load test"],
                    ["Crane No. ___ — Block / Sheave / Limit Sw.", "HH:MM", "", ""],
                ],
            }
        ],
    },
    "stevedore_hold_structural_damage": {
        "name": "Cargo Hold / Hatch Cover / Ladder Structural Damage by Stevedores (BLU Code)",
        "keywords": [
            "hold ladder", "australian ladder", "tank top", "hopper plating", "hold frame", "sounding pipe",
            "grab damage", "bulldozer damage", "excavator", "hatch coaming damage", "hư hỏng hầm hàng",
            "hỏng thang hầm", "thủng đáy hầm", "va đập hầm hàng", "gầu ngoạm làm hỏng", "xe ủi làm hỏng"
        ],
        "group_num": 2,
        "title_en": "LETTER OF PROTEST — STRUCTURAL DAMAGE TO VESSEL BY STEVEDORES' EQUIPMENT",
        "title_vn": "Kháng nghị công nhân bốc xếp / gầu ngoạm / xe ủi làm hư hỏng kết cấu hầm hàng, nắp hầm hoặc ống đo",
        "issuer": "Master",
        "issuer_type": "Master (M/V)",
        "signature_style": SIGNATURE_STYLES[0],
        "meta_r3_left": "HOLD / LOCATION:",
        "meta_r3_right": "NOTIFIED <= 24 HRS:",
        "body_text": (
            "Please be formally advised that on DD/MMM/YY at HH:MM hrs LT (DD/MMM/YY at HH:MM hrs UTC), "
            "during cargo operations onboard M/V ______________________ at ______________________ (position ______________________), "
            "stevedores negligently caused structural / fitting damage inside Cargo Hold / Area ______________________ "
            "contrary to the vessel's Hold Plan & Fittings Notice provided prior to work:\n\n"
            "[  ]  Indentation, puncture, or cracking of tank top, lower hopper, or bulkhead plating by grab / bulldozer\n"
            "[  ]  Bent, detached, or broken hold access ladder, Australian ladder, or intermediate platform\n"
            "[  ]  Damaged sounding pipe, air vent pipe, bilge guard, hatch coaming, or rubber packing\n"
            "[  ]  Seaworthiness assessment required ([  ] Affects Class / Seaworthiness  [  ] Deferrable with Class consent)\n\n"
            "You are hereby invited to attend a joint damage inspection prior to sailing. I hold Stevedores and/or Charterers "
            "fully liable for all temporary and permanent repair costs, Class survey fees, detention, off-hire, and consequences. "
            + STANDARD_RESERVATION_CLAUSE
        ),
        "data_tables": [
            {
                "headers": ["Hold / Frame No.", "Damaged Structure / Fitting", "Dimensions & Cause", "Photos / Class Req."],
                "rows": [
                    ["", "", "", "Photos Taken / Joint Survey"],
                    ["", "", "", ""],
                ],
            }
        ],
    },
    "fresh_water_contaminated_shortage": {
        "name": "Fresh Water Supply Contaminated / High Salinity / Short Delivery (MLC 2006)",
        "keywords": [
            "fresh water", "freshwater", "potable water", "salty water", "brackish", "salinity", "water barge",
            "nước ngọt", "nước ngọt bị mặn", "sà lan nước ngọt", "thiếu nước ngọt", "ô nhiễm nước ngọt"
        ],
        "group_num": 1,
        "title_en": "LETTER OF PROTEST — CONTAMINATED / OFF-SPEC OR SHORT DELIVERY OF FRESH WATER",
        "title_vn": "Kháng nghị nước ngọt cấp lên tàu bị mặn / ô nhiễm không đạt chuẩn sinh hoạt hoặc giao thiếu (MLC 2006)",
        "issuer": "Master & Chief Engineer",
        "issuer_type": "Master (M/V)",
        "signature_style": SIGNATURE_STYLES[1],
        "meta_r3_left": "WATER BARGE / SUPPLIER:",
        "meta_r3_right": "MEASURED SALINITY / QTY:",
        "body_text": (
            "Please be formally advised that on DD/MMM/YY at HH:MM hrs LT (DD/MMM/YY at HH:MM hrs UTC), "
            "during fresh water delivery to M/V ______________________ at ______________________ by Supplier / Water Barge "
            "______________________, the delivered potable water failed to meet safe shipboard drinking water standards "
            "under MLC 2006 (Reg. 3.2) and WHO Guidelines, and/or showed a verified quantity shortage:\n\n"
            "[  ]  Excessive salinity / chloride content measured at ______ ppm (brackish / unfit for human consumption or boiler feed)\n"
            "[  ]  Discolouration, turbidity, sediment, rust, or abnormal odour detected during delivery / manifold sampling\n"
            "[  ]  Verified short delivery: Ordered ______ MT vs Ship's Tank Soundings ______ MT (Shortage: ______ MT)\n"
            "[  ]  Affected Fresh Water Tank(s) No. ______________ isolated; tank flushing, disinfection, and replacement water required\n\n"
            "Representative sealed water samples have been retained onboard. I sign the delivery receipt under protest and hold "
            "Suppliers and responsible parties fully liable for water replacement, tank cleaning/chlorination expenses, laboratory "
            "testing fees, delays, and any resulting crew health or machinery consequences. " + STANDARD_RESERVATION_CLAUSE
        ),
        "data_tables": [
            {
                "headers": ["Parameter / Tank", "Ordered / WHO Standard", "Measured Onboard", "Remarks"],
                "rows": [
                    ["Quantity (MT)", "", "", ""],
                    ["Salinity / Appearance", "< 250 ppm / Clear & Odourless", "", "Sealed sample retained"],
                ],
            }
        ],
    },
    "cargo_lashing_securing_defect": {
        "name": "Improper Cargo Lashing / Securing / Dunnaging (IMO CSS Code)",
        "keywords": [
            "lashing", "securing", "chocking", "dunnage", "turnbuckle", "wire lashing", "css code", "csm",
            "chằng buộc", "chèn lót", "kê đệm", "dây chằng buộc"
        ],
        "group_num": 3,
        "title_en": "LETTER OF PROTEST — IMPROPER CARGO LASHING, DUNNAGING & SECURING (IMO CSS CODE)",
        "title_vn": "Kháng nghị chằng buộc, chèn lót hàng hóa không đúng Sổ tay chằng buộc (CSS Code / CSM)",
        "issuer": "Master",
        "issuer_type": "Master (M/V)",
        "signature_style": SIGNATURE_STYLES[0],
        "meta_r3_left": "CARGO & HOLD / DECK:",
        "meta_r3_right": "INSPECTION TIME:",
        "body_text": (
            "Please be formally advised that on DD/MMM/YY at HH:MM hrs LT onboard M/V ______________________ at ______________________, "
            "inspection of cargo stowage and securing in Hold / Deck ______________________ revealed serious non-compliance with "
            "the vessel's Class-approved Cargo Securing Manual (CSM), SOLAS Reg. VI/5, and the IMO CSS Code:\n\n"
            "[  ]  Insufficient number or SWL of lashing wires, chains, turnbuckles, or web lashings installed\n"
            "[  ]  Substandard, damaged, or uncertified lashing gear / inadequate timber dunnage and chocking\n"
            "[  ]  Improper lashing angles or securing to non-approved structural points instead of designated padeyes\n"
            "[  ]  Vessel sailing cannot commence until securing is rectified and certified safe for sea passage\n\n"
            "All additional lashing materials, shore gang costs, surveyor fees, berth dues, and sailing delays shall be strictly "
            "for Charterers' and/or Shippers' account. " + STANDARD_RESERVATION_CLAUSE
        ),
        "data_tables": [
            {
                "headers": ["Hold / Deck Bay", "Cargo Unit / Lot", "Securing Deficiency Found", "Rectification Required"],
                "rows": [
                    ["", "", "", ""],
                    ["", "", "", ""],
                ],
            }
        ],
    },
    "cargo_infestation_pests": {
        "name": "Cargo Infestation — Live Insects / Pests / Rodents Discovered (Phytosanitary)",
        "keywords": [
            "infestation", "insects", "weevils", "beetles", "pests", "rodents", "rats", "phytosanitary",
            "mối mọt", "côn trùng", "sâu mọt", "chuột", "kiểm dịch thực vật"
        ],
        "group_num": 2,
        "title_en": "LETTER OF PROTEST — LIVE INSECT / PEST INFESTATION OBSERVED IN CARGO",
        "title_vn": "Kháng nghị phát hiện sâu mọt / côn trùng sống trong lô hàng đưa lên tàu trước hoặc trong khi xếp",
        "issuer": "Master",
        "issuer_type": "Master (M/V)",
        "signature_style": SIGNATURE_STYLES[0],
        "meta_r3_left": "CARGO & HOLD(S):",
        "meta_r3_right": "OBSERVED AT:",
        "body_text": (
            "Please be urgently advised that on DD/MMM/YY at HH:MM hrs LT during loading of ______________________ "
            "into Cargo Hold(s) No. ____________ onboard M/V ______________________ at ______________________, "
            "live insects / weevils / pest infestation were observed in cargo delivered from shore stockpile / barges:\n\n"
            "[  ]  All vessel cargo holds were inspected clean, dry, and completely free of insects prior to loading\n"
            "[  ]  Live insects / larvae / webbing observed directly in incoming shore cargo stream / bags / barges\n"
            "[  ]  Loading suspended pending joint phytosanitary inspection, rejection, or mandatory fumigation instructions\n"
            "[  ]  Mate's Receipts and Bills of Lading will be claused unless affected cargo is replaced with sound cargo\n\n"
            "Vessel, Master, and Owners disclaim all liability for cargo infestation, quarantine rejection at discharge port, "
            "fumigation expenses, and delays. " + STANDARD_RESERVATION_CLAUSE
        ),
        "data_tables": [],
    },
    "wrong_offspec_cargo_grade": {
        "name": "Wrong Cargo Grade / Off-Spec / Misdeclared Cargo Delivered",
        "keywords": [
            "wrong grade", "off-spec", "off spec", "misdeclared", "wrong cargo", "mixed grade", "foreign matter",
            "sai chủng loại", "nhầm hàng", "lẫn tạp chất", "sai quy cách hàng"
        ],
        "group_num": 2,
        "title_en": "LETTER OF PROTEST — WRONG CARGO GRADE / OFF-SPEC CARGO PRESENTED FOR LOADING",
        "title_vn": "Kháng nghị chủ hàng giao sai chủng loại, sai quy cách hoặc hàng lẫn tạp chất so với khai báo",
        "issuer": "Master",
        "issuer_type": "Master (M/V)",
        "signature_style": SIGNATURE_STYLES[0],
        "meta_r3_left": "DECLARED CARGO:",
        "meta_r3_right": "HOLD(S) AFFECTED:",
        "body_text": (
            "Please be formally advised that on DD/MMM/YY at HH:MM hrs LT during loading onboard M/V ______________________ "
            "at ______________________, cargo presented into Hold(s) No. ____________ did not match the declared cargo "
            "grade / specification or contained unacceptable foreign material:\n\n"
            "[  ]  Cargo grade / colour / particle size visibly differs from Shipper's Declaration and Stowage Plan\n"
            "[  ]  Presence of foreign debris, stones, scrap metal, wood, plastics, or mixed cargo grades\n"
            "[  ]  Loading halted immediately pending written clarification and joint surveyor sampling\n"
            "[  ]  Shippers requested to discharge off-spec cargo or accept appropriately claused Mate's Receipts / B/Ls\n\n"
            "All shifting, removal, segregation, sampling costs, and delays shall be strictly for Shippers' and/or Charterers' account. "
            + STANDARD_RESERVATION_CLAUSE
        ),
        "data_tables": [],
    },
    "unsafe_gangway_shore_access": {
        "name": "Unsafe Shore Gangway / Quay Access / Terminal Traffic Hazard (SOLAS II-1/3-9)",
        "keywords": [
            "unsafe gangway", "shore gangway", "quay access", "terminal traffic", "poor lighting", "safety net",
            "cầu thang mạn", "lối đi cầu cảng", "thiếu ánh sáng", "mất an toàn lối đi"
        ],
        "group_num": 1,
        "title_en": "LETTER OF PROTEST — UNSAFE SHORE GANGWAY / QUAY ACCESS & LIGHTING (SOLAS II-1/3-9)",
        "title_vn": "Kháng nghị cầu thang bờ, lối đi cầu cảng hoặc hệ thống chiếu sáng mất an toàn cho thuyền viên",
        "issuer": "Master",
        "issuer_type": "Master (M/V)",
        "signature_style": SIGNATURE_STYLES[0],
        "meta_r3_left": "VOYAGE NO.:",
        "meta_r3_right": "BERTH / QUAY:",
        "body_text": (
            "Please be urgently advised that upon berthing M/V ______________________ at ______________________ "
            "on DD/MMM/YY at HH:MM hrs LT, shore access arrangements and quay conditions alongside the vessel were found "
            "unsafe contrary to SOLAS Regulation II-1/3-9, ISM Code, and port occupational safety standards:\n\n"
            "[  ]  Shore-supplied gangway defective, steep, missing handrails/safety net, or improperly secured\n"
            "[  ]  Heavy terminal truck / crane traffic crossing directly beneath gangway landing without barriers or marshals\n"
            "[  ]  Inadequate quay lighting during darkness, slippery cargo spillage, or obstructed emergency escape route\n"
            "[  ]  Safe shore shuttle / access requested immediately for crew embarkation, disembarkation, and emergency response\n\n"
            "Owners disclaim all liability for any personal injury or delay resulting from unsafe terminal access conditions. "
            + STANDARD_RESERVATION_CLAUSE
        ),
        "data_tables": [],
    },
    "bunker_temp_unpumpable": {
        "name": "Bunker Delivery Temperature Excessive / Too Low / High Viscosity (ISO 8217:2024)",
        "keywords": [
            "bunker temperature", "fuel temperature", "cold fuel", "high viscosity", "unpumpable", "flashpoint",
            "nhiệt độ dầu", "dầu quá nóng", "dầu quá lạnh", "độ nhớt cao"
        ],
        "group_num": 5,
        "title_en": "LETTER OF PROTEST — ABNORMAL BUNKER DELIVERY TEMPERATURE / HIGH VISCOSITY",
        "title_vn": "Kháng nghị nhiệt độ dầu nhận quá cao (nguy cơ điểm chớp cháy) hoặc quá thấp khó bơm theo ISO 8217:2024",
        "issuer": "Master & Chief Engineer",
        "issuer_type": "Master (M/V)",
        "signature_style": SIGNATURE_STYLES[1],
        "meta_r3_left": "BARGE & FUEL GRADE:",
        "meta_r3_right": "MEASURED TEMP (°C):",
        "body_text": (
            "Please be formally advised that during bunkering of ______________________ onboard M/V ______________________ "
            "at ______________________ on DD/MMM/YY at HH:MM hrs LT from Bunker Barge ______________________, "
            "the fuel delivery temperature deviated from safe operating limits and ISO 8217:2024 / SOLAS II-2 Reg. 4:\n\n"
            "[  ]  Excessively high fuel temperature (______ °C) risking flashpoint safety, vapour lock, and thermal volume distortion\n"
            "[  ]  Insufficient fuel temperature (______ °C) / high viscosity causing excessive manifold pressure and slow pumping\n"
            "[  ]  Discrepancy between BDN stated temperature (______ °C) and vessel manifold / tank thermometer (______ °C)\n\n"
            "I sign the BDN under protest and hold Suppliers fully responsible for resulting quantity discrepancies, "
            "extra tank heating steam/fuel costs, pumping delays, and safety risks. " + STANDARD_RESERVATION_CLAUSE
        ),
        "data_tables": [
            {
                "headers": ["Fuel Grade", "BDN Temp (°C)", "Ship Manifold / Tank Temp (°C)", "Impact / Remarks"],
                "rows": [
                    ["", "", "", ""],
                ],
            }
        ],
    },
    "shore_tug_mooring_delay": {
        "name": "Delay in Tugboats / Mooring Boats / Line Handlers (Berthing or Unberthing)",
        "keywords": [
            "line handlers", "mooring boat", "mooring gang", "tug delay", "no tugs", "unberthing delay",
            "chậm tàu lai", "chậm xuồng buộc dây", "công nhân buộc dây", "chậm rời cầu"
        ],
        "group_num": 1,
        "title_en": "LETTER OF PROTEST — DELAY IN TUGBOATS / MOORING BOAT / LINE HANDLERS",
        "title_vn": "Kháng nghị chậm bố trí tàu lai, xuồng buộc dây hoặc tổ buộc dây làm chậm cập cầu / rời cầu",
        "issuer": "Master",
        "issuer_type": "Master (M/V)",
        "signature_style": SIGNATURE_STYLES[0],
        "meta_r3_left": "VOYAGE NO.:",
        "meta_r3_right": "SCHEDULED / ACTUAL TIME:",
        "body_text": (
            "Please be formally advised that on DD/MMM/YY onboard M/V ______________________ at ______________________, "
            "vessel [  ] berthing  [  ] shifting  [  ] unberthing was unduly delayed despite the vessel being ready in all respects "
            "at HH:MM hrs LT (DD/MMM/YY HH:MM hrs UTC):\n\n"
            "[  ]  Ordered harbour tugboat(s) arrived late or were unavailable at scheduled time\n"
            "[  ]  Shore line handlers / mooring gang / mooring boat failed to attend quay on time\n"
            "[  ]  Resulting missed tidal window, pilot cancellation, extra berth occupancy dues, and sailing delay\n\n"
            "All time lost, extra pilotage / tug cancellation charges, and berth dues shall be strictly for responsible parties' "
            "and/or Charterers' account. " + STANDARD_RESERVATION_CLAUSE
        ),
        "data_tables": [
            {
                "headers": ["Scheduled Event", "Ordered Time (LT)", "Actual Time (LT)", "Total Delay"],
                "rows": [
                    ["Pilot / Tugboats / Line Handlers", "HH:MM", "HH:MM", ""],
                ],
            }
        ],
    },
    "unauthorized_drone_boarding_photo": {
        "name": "Unauthorized Boarding / Drone / Refusal of Master's Safety Orders (ISPS)",
        "keywords": [
            "unauthorized boarding", "drone", "refused master", "disobeyed", "smoking on deck", "intoxicated", "drunk",
            "lên tàu trái phép", "flycam", "say rượu", "không tuân lệnh thuyền trưởng"
        ],
        "group_num": 1,
        "title_en": "LETTER OF PROTEST — UNAUTHORIZED BOARDING / DISREGARD OF MASTER'S SAFETY ORDERS",
        "title_vn": "Kháng nghị người lên tàu trái phép, vi phạm an ninh ISPS hoặc bất tuân lệnh an toàn của Thuyền trưởng",
        "issuer": "Master",
        "issuer_type": "Master (M/V)",
        "signature_style": SIGNATURE_STYLES[0],
        "meta_r3_left": "VOYAGE NO.:",
        "meta_r3_right": "ISPS SECURITY LEVEL:",
        "body_text": (
            "Please be urgently advised that on DD/MMM/YY at HH:MM hrs LT onboard M/V ______________________ at ______________________, "
            "shore personnel / third parties committed serious security and discipline breaches contrary to SOLAS Ch. XI-2 (ISPS Code) "
            "and the Master's overriding authority under ISM Code Section 5.2:\n\n"
            "[  ]  Unauthorized person(s) boarded the vessel or entered restricted areas without Master's permission / ID check\n"
            "[  ]  Shore worker(s) suspected intoxicated / under influence of alcohol or drugs working onboard\n"
            "[  ]  Unauthorized drone overflight / filming of vessel operations without Master's and PFSO consent\n"
            "[  ]  Refusal to obey Duty Officer / Master's direct safety instructions; personnel escorted ashore\n\n"
            "Vessel, Master, and Owners disclaim all liability for any injury, incident, or operational delay arising therefrom. "
            + STANDARD_RESERVATION_CLAUSE
        ),
        "data_tables": [],
    },
}


# Bilingual keyword -> Operational Group classifier
_GROUP_HINTS: List[Tuple[int, List[str]]] = [
    (5, ["bunker", "fuel", "bdn", "vlsfo", "hsfo", "mgo", "lsmgo", "barge", "mfm", "oil spill", "biofuel", "fame", "dầu", "nhận dầu", "sà lan dầu"]),
    (4, ["at sea", "voyage", "sea protest", "cyclone", "typhoon", "storm", "heavy weather", "deviation", "off-hire", "cii", "eexi", "ballast exchange", "general average", "piracy", "trên biển", "bão", "hành trình"]),
    (3, ["after loading", "after discharge", "draft survey", "b/l", "bill of lading", "mate's receipt", "deadfreight", "trimming", "empty hold", "clearance", "fumigation", "short landing", "lashing", "securing", "sau khi làm hàng", "vận đơn", "xông trùng", "xuất cảnh", "chằng buộc"]),
    (2, ["during loading", "during discharge", "stevedore", "rain", "wet cargo", "spillage", "crane", "crane wire", "wire rope", "grab", "bulldozer", "moisture", "tml", "loading rate", "loading plan", "dust", "slings", "infestation", "trong khi làm hàng", "công nhân", "mưa", "cẩu", "cáp cẩu", "độ ẩm"]),
    (1, ["arrival", "nor", "anchorage", "berth", "pilot", "tug", "depth", "ukc", "fender", "hold cleanliness", "cargo declaration", "loi", "indemnity", "stowaway", "isps", "garbage", "reception", "fresh water", "gangway", "trước khi làm hàng", "hoa tiêu", "cầu cảng", "neo", "nước ngọt"]),
]

_IMO_CITATIONS: List[Tuple[str, List[str]]] = [
    ("SOLAS Reg. V/23 & Res. MSC.572(110)", ["pilot", "ladder", "boarding", "hoa tiêu"]),
    ("SOLAS Reg. II-1/3-13 & MSC.1/Circ.1663", ["crane", "wire", "lifting", "sling", "shackle", "winch", "swl", "jib", "block", "sheave", "cẩu", "cáp cẩu", "nâng"]),
    ("SOLAS Ch. VI & IMSBC Code (Amdt. 08-25, Res. MSC.575(110))", ["bulk", "moisture", "tml", "liquefaction", "trim", "cargo declaration", "temperature", "heating", "hàng rời", "độ ẩm"]),
    ("International Grain Code (Res. MSC.552(108))", ["grain", "wheat", "corn", "soybean", "heeling", "ngũ cốc"]),
    ("SOLAS Reg. VI/7, Ch. XII & IMO BLU Code (Res. A.862(20))", ["loading rate", "loading plan", "sequence", "stress", "ballast", "de-ballast", "ship-loader", "tốc độ rót", "hầm hàng"]),
    ("SOLAS Reg. VI/5 & IMO CSS Code", ["lashing", "securing", "dunnage", "chằng buộc", "chèn lót"]),
    ("MARPOL Annex VI (ISO 8217:2024 & MEPC.182(59))", ["bunker", "fuel", "sulphur", "eca", "bdn", "biofuel", "fame", "cii", "eexi", "dầu"]),
    ("MARPOL Annex V / Annex I", ["garbage", "sludge", "waste", "oil spill", "pollution", "reception", "rác", "ô nhiễm"]),
    ("BWM Convention (Reg. B-4 / D-2)", ["ballast water", "bwms", "bwts", "nước dằn"]),
    ("ISM Code Sec. 5.2 & SOLAS Reg. V/34-1", ["unsafe", "safety", "weather", "storm", "cyclone", "ice", "war", "an toàn", "nguy hiểm", "bất cẩn"]),
    ("ISPS Code (SOLAS Ch. XI-2)", ["security", "stowaway", "gangway", "unauthorized", "drone", "an ninh", "trốn tàu", "trái phép"]),
    ("MLC 2006 & FAL Convention", ["crew", "medical", "quarantine", "immigration", "fresh water", "potable", "thuyền viên", "y tế", "nước ngọt"]),
    ("Hague / Hague-Visby Rules", ["b/l", "bill of lading", "shortage", "damage", "clean", "vận đơn", "hư hỏng", "hỏng"]),
]

# Comprehensive Vietnamese -> Formal Maritime English dictionary (longest phrases first)
_VN_TO_EN_PHRASES: List[Tuple[str, str]] = [
    ("công nhân bờ dùng cẩu tàu làm hỏng crane wire", "stevedore negligence damaging ship's crane wire rope"),
    ("công nhân bờ dùng cẩu tàu", "stevedores operating ship's crane"),
    ("công nhân bốc xếp", "stevedores"),
    ("công nhân bờ", "shore stevedores"),
    ("công nhân", "stevedores"),
    ("làm hỏng cáp cẩu", "damaged ship's crane wire rope"),
    ("đứt cáp cẩu", "parted ship's crane wire rope"),
    ("hỏng cáp cẩu", "damaged crane wire rope"),
    ("cáp cẩu tàu", "ship's crane wire rope"),
    ("cáp cẩu", "crane wire rope"),
    ("cẩu tàu", "ship's crane"),
    ("cẩu bờ", "shore crane"),
    ("do bất cẩn khi sử dụng", "due to careless and negligent operation"),
    ("do bất cẩn", "due to negligence and careless handling"),
    ("bất cẩn", "negligent operation"),
    ("làm hỏng", "damaged"),
    ("làm hư hỏng", "damaged"),
    ("hư hỏng", "damage"),
    ("bị hỏng", "damaged"),
    ("bị gãy", "broken"),
    ("bị rách", "torn"),
    ("tàu lai đâm", "tugboat contact / collision with vessel"),
    ("tàu hoa tiêu", "pilot boat"),
    ("thang hoa tiêu", "pilot ladder"),
    ("hoa tiêu", "pilot"),
    ("sà lan nước ngọt", "fresh water barge"),
    ("nước ngọt bị mặn", "contaminated / brackish fresh water delivery"),
    ("nước ngọt", "fresh water supply"),
    ("nước dằn", "ballast water"),
    ("xông trùng", "cargo fumigation"),
    ("khử trùng", "cargo fumigation"),
    ("rác thải", "MARPOL Annex V garbage reception"),
    ("cặn dầu", "MARPOL Annex I oil sludge reception"),
    ("nhận dầu", "bunkering operations"),
    ("sà lan dầu", "bunker barge"),
    ("thiếu dầu", "bunker shortage"),
    ("nhiên liệu sinh học", "biofuel / FAME bunker specification"),
    ("vận đơn sạch", "demand for clean Bills of Lading"),
    ("vận đơn", "Bills of Lading"),
    ("trời mưa", "rain exposure / failure to suspend cargo work during rainfall"),
    ("hầm hàng", "cargo hold(s)"),
    ("nắp hầm", "hatch covers"),
    ("thành miệng hầm", "hatch coaming"),
    ("thang hầm", "hold access ladder"),
    ("đáy hầm", "tank top plating"),
    ("chuyển cầu", "repeated berth shifting"),
    ("dời cầu", "berth shifting"),
    ("chậm cấp cầu", "delay in berthing"),
    ("chậm xuất cảnh", "delay in port clearance / departure"),
    ("chậm tàu lai", "delay in tugboats"),
    ("hải quan", "customs formalities"),
    ("bụi hàng", "cargo dust / environmental stoppage"),
    ("độ ẩm", "cargo moisture content"),
    ("san gạt", "improper cargo trimming"),
    ("rơi vãi", "cargo spillage"),
    ("người trốn tàu", "stowaway / ISPS port security breach"),
    ("an ninh cảng", "ISPS port security breach"),
    ("vướng neo", "fouled anchor / underwater obstruction"),
    ("trôi neo", "anchor dragging"),
    ("bão", "tropical cyclone / severe weather deviation"),
    ("mất điện bờ", "shore terminal power outage"),
    ("mất mạng", "terminal / customs IT outage"),
    ("thay thuyền viên", "crew change / immigration delay"),
    ("chằng buộc", "cargo lashing and securing"),
    ("chèn lót", "cargo dunnaging and chocking"),
    ("sâu mọt", "live insect infestation in cargo"),
    ("côn trùng", "live insect infestation"),
    ("cầu thang mạn", "gangway / shore access"),
    ("chậm trễ", "undue delay"),
    ("chậm", "delay"),
    ("mất an toàn", "unsafe conditions"),
    ("không an toàn", "unsafe conditions"),
    ("bị mặn", "high salinity / brackish contamination"),
    ("tràn dầu", "oil overflow / spillage"),
    ("gầu ngoạm", "cargo grab"),
    ("xe ủi", "bulldozer"),
    ("băng tải", "shore conveyor belt"),
    ("phễu rót", "shore hopper"),
    ("sai chủng loại", "wrong cargo grade / off-spec cargo"),
    ("lẫn tạp chất", "cargo contamination / commingling"),
    ("dây buộc tàu", "mooring lines"),
    ("đệm va", "berth fenders"),
    ("độ sâu", "insufficient depth / UKC"),
    ("vệ sinh hầm", "hold cleanliness"),
]

# Meta-prompt noise patterns that users type when asking the app to write an LOP
_META_PROMPT_RE = re.compile(
    r"\b(?:viết\s+(?:giúp\s+tôi\s+|cho\s+tôi\s+)?(?:1|một)?\s*(?:bản\s+|mẫu\s+)?(?:letter\s+[oòóôõ]\w*\s+protest|lop|thư\s+kháng\s+nghị|kháng\s+nghị)"
    r"|tạo\s+(?:1|một)?\s*(?:mẫu|biểu\s+mẫu|form)\s*(?:lop|kháng\s+nghị)?"
    r"|lập\s+(?:biên\s+bản|thư)?\s*kháng\s+nghị"
    r"|write\s+(?:a|an|me\s+a)?\s*(?:new\s+)?(?:letter\s+of\s+protest|lop|note\s+of\s+protest)(?:\s+for|\s+about|\s+regarding)?"
    r"|draft\s+(?:a|an)?\s*(?:new\s+)?(?:letter\s+of\s+protest|lop)(?:\s+for|\s+about|\s+regarding)?"
    r"|generate\s+(?:a|an)?\s*(?:new\s+)?(?:letter\s+of\s+protest|lop)(?:\s+for|\s+about|\s+regarding)?"
    r"|letter\s+[oòóôõ]f?\s+protest)\b",
    re.IGNORECASE,
)


def has_vietnamese_chars(text: str) -> bool:
    return bool(re.search(r"[\u00C0-\u1EF9]", text or ""))


_EXTRA_VN_MARITIME: List[Tuple[str, str]] = [
    ("công nhân cảng", "port stevedores"),
    ("mặt boong tàu", "vessel main deck"),
    ("boong tàu", "vessel deck"),
    ("mặt boong", "main deck"),
    ("trơn trượt", "slipping hazard"),
    ("làm bẩn", "contamination and fouling of"),
    ("làm rơi", "dropped"),
    ("thùng sơn", "paint drum"),
    ("khu vực làm hàng", "cargo working area"),
    ("cầu cảng", "berth / quay"),
    ("mất điện", "power outage"),
    ("cháy nổ", "fire and explosion hazard"),
    ("hút thuốc", "unauthorized smoking"),
    ("bảo hộ lao động", "mandatory PPE"),
    ("không đeo", "failure to wear"),
    ("thiếu", "shortage of"),
]

# Known pure-ASCII English words that may appear inside a mixed Vietnamese/English prompt
_ALLOWED_MIXED_EN = {
    "crane", "wire", "rope", "grab", "hook", "jib", "boom", "block", "sheave", "winch", "hatch",
    "cover", "coaming", "hold", "holds", "cargo", "bulk", "grain", "steel", "coil", "coils",
    "bunker", "bunkers", "fuel", "vlsfo", "hsfo", "lsmgo", "mgo", "mdo", "bdn", "mfm", "fame",
    "biofuel", "pilot", "ladder", "tug", "tugboat", "berth", "anchorage", "anchor", "chain",
    "mooring", "fender", "bollard", "gangway", "ballast", "bilge", "tank", "draft", "survey",
    "trimming", "lashing", "dunnage", "fumigation", "phosphine", "ph3", "moisture", "tml",
    "liquefaction", "spillage", "shortage", "damage", "damaged", "broken", "bent", "kinked",
    "delay", "delayed", "stoppage", "slow", "rain", "wet", "rust", "paint", "oil", "water",
    "salinity", "ppm", "swl", "ukc", "sof", "nor", "bl", "b/l", "loi", "lop", "solas", "marpol",
    "imsbc", "ism", "isps", "mlc", "blu", "css", "bwm", "bwms", "psc", "imo", "class", "vdr",
    "ppe", "drone", "stowaway", "stevedore", "stevedores", "terminal", "charterer", "shipper",
    "receiver", "surveyor", "barge", "lighter", "forklift", "bulldozer", "excavator", "conveyor",
    "hopper", "weighbridge", "customs", "quarantine", "immigration", "cyber", "edi", "off-hire",
    "deadfreight", "demurrage", "detention", "overage", "contamination", "commingling", "infestation",
}


def sanitize_and_translate_lop_topic(raw_text: str) -> Tuple[str, str]:
    """
    Clean user prompt (strip meta-commands like 'viết 1 letter ò protest') and translate
    Vietnamese maritime phrases into crisp formal English — guaranteed ZERO Vietnamese word leakage
    (including non-diacritic Vietnamese words like 'boong', 'khu', 'xuong').
    Returns (clean_english_topic, original_clean_summary_for_vn_title).
    """
    raw = re.sub(r"\s+", " ", (raw_text or "").strip())
    if not raw:
        return "Shipboard Operational Irregularity", "Sự cố khai thác trên tàu"

    stripped = _META_PROMPT_RE.sub(" ", raw)
    stripped = re.sub(r"\s+", " ", stripped).strip(" ,.-;:!?")
    orig_summary = stripped or raw

    if not has_vietnamese_chars(stripped):
        en_clean = re.sub(r"^(?:when|about|regarding|for|that|because)\s+", "", stripped, flags=re.IGNORECASE).strip(" ,.-;:")
        return (en_clean or "Shipboard Operational Irregularity"), orig_summary

    # Match Vietnamese maritime phrases (longest first) and record matched English segments in order of appearance!
    all_phrases = sorted(_VN_TO_EN_PHRASES + _EXTRA_VN_MARITIME, key=lambda kv: -len(kv[0]))
    work = stripped.lower()
    matched_spans: List[Tuple[int, str]] = []
    occupied = [False] * len(work)

    for vn, en in all_phrases:
        start = 0
        while True:
            idx = work.find(vn, start)
            if idx == -1:
                break
            end = idx + len(vn)
            if not any(occupied[idx:end]):
                for k in range(idx, end):
                    occupied[k] = True
                matched_spans.append((idx, en))
            start = end

    # Also capture any genuine English maritime/technical tokens or numbers (e.g. "Crane No. 2", "450 ppm") not already covered
    for m in re.finditer(r"\b[A-Za-z0-9/\-]+\b", work):
        s, e = m.span()
        if any(occupied[s:e]):
            continue
        tok = m.group(0).lower()
        if tok in _ALLOWED_MIXED_EN:
            matched_spans.append((s, tok))

    matched_spans.sort(key=lambda x: x[0])
    pieces = []
    for _, seg in matched_spans:
        seg_c = seg.strip()
        if seg_c and (not pieces or pieces[-1].lower() != seg_c.lower()):
            pieces.append(seg_c)

    en_result = re.sub(r"\s+", " ", " ".join(pieces)).strip(" ,.-;:")
    if len(en_result) < 8:
        en_result = "Operational Irregularity / Third-Party Negligence"
    return en_result, orig_summary


def _tokenize(text: str) -> List[str]:
    return [w for w in re.split(r"[^a-zA-Z0-9\u00C0-\u1EF9]+", (text or "").lower()) if len(w) >= 2]


def find_matching_existing_forms(engine, query: str, limit: int = 5) -> List[Tuple[int, Any]]:
    """
    Search existing forms (68 built-in + custom) for matches against `query`.
    Returns sorted list of (score, FormSummary).
    """
    q = (query or "").strip().lower()
    if not q:
        return []
    en_q, _ = sanitize_and_translate_lop_topic(q)
    q_tokens = list(dict.fromkeys(_tokenize(q) + _tokenize(en_q)))
    if not q_tokens:
        return []

    scored: List[Tuple[int, Any]] = []
    for fs in engine.forms:
        hay = f"{fs.code} {fs.title_en} {fs.title_vn} {fs.group_en} {fs.group_vn} {fs.issuer}".lower()
        score = 0
        if q in hay:
            score += 50
        for tok in q_tokens:
            if tok in ("letter", "protest", "vessel", "ship", "form", "cargo"):
                continue
            if tok in fs.title_en.lower():
                score += 14
            elif tok in fs.title_vn.lower():
                score += 12
            elif tok in hay:
                score += 5
        if score >= 14:
            scored.append((score, fs))

    scored.sort(key=lambda x: (-x[0], x[1].code))
    return scored[:limit]


def find_best_blueprint(query: str) -> Optional[str]:
    """Return blueprint key if query closely matches one of the 30 curated IMO/maritime blueprints."""
    q_raw = (query or "").strip().lower()
    if not q_raw:
        return None
    en_q, _ = sanitize_and_translate_lop_topic(q_raw)
    combined = f"{q_raw} {en_q.lower()}"

    best_key = None
    best_score = 0
    for key, bp in MARITIME_BLUEPRINTS.items():
        score = 0
        matched_kws = 0
        for kw in bp.get("keywords", []):
            if kw in combined:
                matched_kws += 1
                score += 12 + len(kw) * 2
        if matched_kws >= 2:
            score += 18  # strong multi-keyword boost
        if score > best_score:
            best_score = score
            best_key = key
    return best_key if best_score >= 16 else None


def get_blueprint_spec(engine, blueprint_key: str) -> Dict[str, Any]:
    """Build a ready-to-sync CustomForm spec from a curated IMO blueprint."""
    bp = MARITIME_BLUEPRINTS[blueprint_key]
    g_num = int(bp["group_num"])
    return {
        "code": engine.suggest_next_code(g_num),
        "group_num": g_num,
        "title_en": bp["title_en"],
        "title_vn": bp["title_vn"],
        "issuer": bp["issuer"],
        "issuer_type": bp["issuer_type"],
        "signature_style": bp["signature_style"],
        "salutation": "Dear Sirs,",
        "meta_r3_left": bp["meta_r3_left"],
        "meta_r3_right": bp["meta_r3_right"],
        "body_text": bp["body_text"],
        "data_tables": [dict(t) for t in (bp.get("data_tables") or [])],
    }


def _detect_archetype(low: str) -> str:
    if any(k in low for k in ("crane", "wire", "equipment", "damage", "broken", "struck", "collision", "dent", "bent", "hỏng", "hư hỏng", "gãy", "va đập", "bất cẩn", "negligen")):
        return "equipment_damage"
    if any(k in low for k in ("bunker", "fuel", "bdn", "vlsfo", "hsfo", "lsmgo", "barge", "dầu", "nhiên liệu")):
        return "bunker_dispute"
    if any(k in low for k in ("cargo", "wet", "rain", "moisture", "shortage", "contamination", "rust", "mould", "hàng", "mưa", "độ ẩm", "lẫn tạp")):
        return "cargo_defect"
    if any(k in low for k in ("delay", "slow", "stoppage", "waiting", "congestion", "clearance", "chậm", "đợi", "dừng")):
        return "delay_detention"
    if any(k in low for k in ("safety", "security", "isps", "unauthorized", "smoking", "ppe", "an toàn", "an ninh")):
        return "safety_security"
    if any(k in low for k in ("weather", "storm", "cyclone", "swell", "sea", "anchor", "berth", "depth", "bão", "sóng", "neo", "cầu cảng")):
        return "navigation_weather"
    return "operational_general"


def generate_form_spec(
    engine,
    topic: str,
    extra_details: str = "",
    group_override: int = 0,
    include_table: bool = True,
) -> Tuple[Dict[str, Any], str]:
    """
    Automatically synthesize a complete, P&I-grade, IMO-aligned, Full Auto Mode English LOP/Notice
    for ANY situation not present in the software (zero raw Vietnamese leaked into English output).
    Returns (spec_dict, source_label).
    """
    combined_q = f"{topic} {extra_details}".strip()
    bp_key = find_best_blueprint(combined_q)
    if bp_key:
        spec = get_blueprint_spec(engine, bp_key)
        if group_override in (1, 2, 3, 4, 5) and group_override != spec["group_num"]:
            spec["group_num"] = group_override
            spec["code"] = engine.suggest_next_code(group_override)
        if extra_details.strip():
            lines = [ln.strip() for ln in extra_details.strip().splitlines() if ln.strip()]
            en_bullets = []
            for ln in lines:
                en_ln, _ = sanitize_and_translate_lop_topic(ln)
                if en_ln:
                    en_bullets.append(f"[  ]  {en_ln[0].upper() + en_ln[1:]}")
            if en_bullets:
                spec["body_text"] = spec["body_text"].replace(
                    STANDARD_RESERVATION_CLAUSE,
                    "\n".join(en_bullets) + "\n\n" + STANDARD_RESERVATION_CLAUSE,
                )
        if not include_table:
            spec["data_tables"] = []
        return spec, f"IMO Legal Blueprint: {MARITIME_BLUEPRINTS[bp_key]['name']}"

    # ---- UPGRADED P&I-GRADE SEMANTIC MARITIME SYNTHESIZER ----
    en_topic, orig_vn = sanitize_and_translate_lop_topic(topic)
    low = f"{combined_q.lower()} {en_topic.lower()}"
    archetype = _detect_archetype(low)

    # 1. Detect Operational Group (1..5)
    g_num = group_override if group_override in (1, 2, 3, 4, 5) else 2
    if group_override not in (1, 2, 3, 4, 5):
        best_g, best_hits = 2, 0
        for cand_g, kws in _GROUP_HINTS:
            hits = sum(1 for kw in kws if kw in low)
            if hits > best_hits:
                best_hits = hits
                best_g = cand_g
        g_num = best_g

    # 2. Detect applicable IMO regulations
    matched_imo: List[str] = []
    for cite, kws in _IMO_CITATIONS:
        if any(kw in low for kw in kws):
            matched_imo.append(cite)
    imo_clause = (
        f" and applicable IMO regulations ({'; '.join(matched_imo[:2])})"
        if matched_imo
        else " and applicable international maritime safety and commercial regulations"
    )

    # 3. Crisp formal English Title (never raw Vietnamese, never > 88 chars)
    title_subject = re.sub(r"\s+", " ", en_topic).strip(" ,.-;:").upper()
    if len(title_subject) > 72:
        title_subject = title_subject[:72].rsplit(" ", 1)[0]
    if any(title_subject.startswith(p) for p in ("LETTER OF PROTEST", "NOTE OF PROTEST", "NOTICE OF", "LETTER OF INDEMNITY", "CERTIFICATE")):
        title_en = title_subject
    else:
        title_en = f"LETTER OF PROTEST — {title_subject}"

    # 4. Issuer & Signature Style
    if archetype == "bunker_dispute":
        sig_style = SIGNATURE_STYLES[1]
        issuer = "Master & Chief Engineer"
        issuer_type = "Master (M/V)"
        r3_left, r3_right = "BARGE / GRADE:", "BDN NO.:"
    elif any(k in low for k in ("tanker", "m/t", "cargo tank", "ullage")):
        sig_style = SIGNATURE_STYLES[0]
        issuer = "Master"
        issuer_type = "Master (M/T — Tanker)"
        r3_left, r3_right = "VOYAGE NO.:", "VESSEL POSITION:"
    elif any(k in low for k in ("indemnity", "loi", "hold harmless")):
        sig_style = SIGNATURE_STYLES[3]
        issuer = "Charterer / Requestor"
        issuer_type = "Requestor / Company"
        r3_left, r3_right = "VOYAGE NO.:", "VESSEL POSITION:"
    else:
        sig_style = SIGNATURE_STYLES[0]
        issuer = "Master"
        issuer_type = "Master (M/V)"
        r3_left, r3_right = "VOYAGE NO.:", "VESSEL POSITION:"

    vessel_pfx = "M/T" if "M/T" in issuer_type else "M/V"

    # 5. Archetype-specific P&I legal body & domain-matched Data Table
    if archetype == "equipment_damage":
        opening = (
            f"Please be formally advised that on DD/MMM/YY at HH:MM hrs LT (DD/MMM/YY at HH:MM hrs UTC), "
            f"during operations onboard {vessel_pfx} ______________________ at ______________________ "
            f"(position ______________________), shore personnel / third-party operators caused damage involving "
            f"{en_topic} through negligent handling contrary to the governing Charter Party{imo_clause}:"
        )
        default_bullets = [
            "Affected ship's equipment / structure was in full sound working order with valid certificates prior to incident",
            "Negligent / improper operation or disregard of shipboard safety instructions directly caused the damage",
            "Affected equipment / area immediately isolated for safety; Class / competent technician assessment required",
            "Contemporaneous evidence preserved (Dated Photographs, Crew Witness Statements & Deck Logbook Extract)",
        ]
        closing_liability = (
            "You are hereby invited to appoint your representative / surveyor to attend an immediate joint damage "
            "inspection prior to departure. I hold all responsible parties and/or Charterers strictly and fully liable "
            "for all temporary and permanent repair costs, spare parts replacement, Classification Society survey fees, "
            "operational downtime, detention, off-hire, and consequential losses. "
        )
        tbl_spec = {
            "headers": ["Equipment / Location", "Time (LT)", "Nature & Extent of Damage", "Operational Status / Repair"],
            "rows": [
                ["", "HH:MM", "", "Joint Survey Requested"],
                ["", "HH:MM", "", ""],
            ],
        }
    elif archetype == "cargo_defect":
        opening = (
            f"Please be formally advised that on DD/MMM/YY at HH:MM hrs LT (DD/MMM/YY at HH:MM hrs UTC), "
            f"during cargo operations onboard {vessel_pfx} ______________________ at ______________________ "
            f"(position ______________________), a cargo irregularity concerning {en_topic} occurred contrary to "
            f"the governing Charter Party{imo_clause}:"
        )
        default_bullets = [
            "Defective / off-spec / affected cargo condition observed prior to or during handling in Hold(s) No. ________",
            "Shippers / Terminal / Stevedores notified immediately to suspend affected work and segregate sound cargo",
            "Unless affected cargo is removed and replaced prior to sailing, Mate's Receipts & B/Ls will be claused per Hague-Visby Art. III r.3",
            "Joint surveyor inspection invited; photographic records and logbook entries maintained onboard",
        ]
        closing_liability = (
            "Vessel, Master, and Owners disclaim all responsibility and liability for any cargo damage, shortage, "
            "contamination, quarantine rejection, segregation costs, or delays arising therefrom. "
        )
        tbl_spec = {
            "headers": ["Hold / B/L No.", "Est. Affected Qty (MT)", "Observed Cargo Condition", "Action Taken"],
            "rows": [
                ["", "", "", ""],
                ["", "", "", ""],
            ],
        }
    elif archetype == "delay_detention":
        opening = (
            f"Please be formally advised that on DD/MMM/YY at HH:MM hrs LT (DD/MMM/YY at HH:MM hrs UTC), "
            f"{vessel_pfx} ______________________ at ______________________ (position ______________________), "
            f"being ready in all respects, suffered undue operational delay due to {en_topic} entirely outside "
            f"the vessel's control:"
        )
        default_bullets = [
            "Vessel remained ready in all respects to proceed / work continuously without interruption",
            "Delay caused solely by shore-side / third-party failure, unavailability, or administrative hold-up",
            "Resulting loss of berth window, tidal window, or sailing schedule recorded in Statement of Facts (SOF)",
        ]
        closing_liability = (
            "All time lost shall count in full as laytime / on-hire, and all resulting demurrage, detention, "
            "extra berth occupancy dues, and port charges shall be strictly for Charterers' / responsible parties' account. "
        )
        tbl_spec = {
            "headers": ["Date", "From (LT)", "To (LT)", "Cause / SOF Remarks"],
            "rows": [
                ["DD/MMM/YY", "HH:MM", "HH:MM", ""],
                ["DD/MMM/YY", "HH:MM", "HH:MM", ""],
            ],
        }
    elif archetype == "safety_security":
        opening = (
            f"Please be urgently advised that on DD/MMM/YY at HH:MM hrs LT (DD/MMM/YY at HH:MM hrs UTC), "
            f"while {vessel_pfx} ______________________ was at ______________________ (position ______________________), "
            f"a serious safety / security breach involving {en_topic} occurred contrary to shipboard safety regulations{imo_clause}:"
        )
        default_bullets = [
            "Despite Duty Officer / Safety Officer warnings, unsafe or non-compliant practice was not rectified promptly",
            "Under ISM Code Section 5.2 and SOLAS Reg. V/34-1, Master reserves authority to suspend operations until full compliance is restored",
            "Incident logged in Deck Logbook / Security Log; PFSO and Local Agents notified accordingly",
        ]
        closing_liability = (
            "Vessel, Master, and Owners disclaim all liability for any personal injury, accident, regulatory fine, "
            "or operational stoppage resulting from this breach, and hold responsible parties fully liable. "
        )
        tbl_spec = {
            "headers": ["Time (LT)", "Location Onboard", "Breach Observed & Persons Involved", "Corrective Action"],
            "rows": [
                ["HH:MM", "", "", ""],
            ],
        }
    else:
        opening = (
            f"Please be formally advised that on DD/MMM/YY at HH:MM hrs LT (DD/MMM/YY at HH:MM hrs UTC), "
            f"while {vessel_pfx} ______________________ was at ______________________ (position ______________________), "
            f"an operational irregularity involving {en_topic} occurred contrary to the governing Charter Party{imo_clause}:"
        )
        default_bullets = [
            f"Observed irregularity / non-compliance: {en_topic[0].upper() + en_topic[1:]} — details: ________________________",
            "Vessel remained fully compliant with all statutory certificates, safety procedures, and Charter Party terms",
            "Responsible party notified promptly to take immediate remedial action and prevent further loss or delay",
            "Contemporaneous evidence recorded (Photographs, Deck/Engine Logbook Extracts & Witness Statements)",
        ]
        closing_liability = (
            "Vessel, Master, and Owners disclaim all liability for any resulting loss, damage, delay, off-hire, fines, "
            "or extra expenses, and invite a joint verification prior to departure. "
        )
        tbl_spec = {
            "headers": ["Date / Time (LT)", "Location / Hold / Unit", "Observed Details / Quantity", "Remarks / Action"],
            "rows": [
                ["DD/MMM/YY  HH:MM", "", "", ""],
                ["DD/MMM/YY  HH:MM", "", "", ""],
            ],
        }

    # Incorporate any user-entered Extra Details (translated cleanly)
    detail_lines = [ln.strip() for ln in (extra_details or "").splitlines() if ln.strip()]
    if detail_lines:
        user_bullets = []
        for ln in detail_lines:
            en_ln, _ = sanitize_and_translate_lop_topic(ln)
            if en_ln:
                user_bullets.append(en_ln[0].upper() + en_ln[1:])
        bullets_final = user_bullets + default_bullets[:2]
    else:
        bullets_final = default_bullets

    chk_block = "\n".join(f"[  ]  {b}" for b in bullets_final)
    body_text = f"{opening}\n\n{chk_block}\n\n{closing_liability}{STANDARD_RESERVATION_CLAUSE}"

    spec = {
        "code": engine.suggest_next_code(g_num),
        "group_num": g_num,
        "title_en": title_en,
        "title_vn": f"Kháng nghị (Auto-Generated): {orig_vn[:90]}",
        "issuer": issuer,
        "issuer_type": issuer_type,
        "signature_style": sig_style,
        "salutation": "Dear Sirs,",
        "meta_r3_left": r3_left,
        "meta_r3_right": r3_right,
        "body_text": body_text,
        "data_tables": [tbl_spec] if include_table else [],
    }
    return spec, f"Maritime Legal Synthesizer ({archetype.replace('_', ' ').title()} — Offline P&I Standard)"
