"""Centralized decoder registry with tag → decoder mapping, priorities, and validation rules.

Architecture: Schema-Driven Parser — Agent 5
All known tag definitions consolidated in one place for deterministic dispatch.
"""

from dataclasses import dataclass
from typing import Optional, Callable, Dict, List, Tuple, Union
import threading


@dataclass
class TagDecoder:
    tag: int
    name: str
    decoder_fn: Optional[Callable] = None
    container: bool = False
    min_length: int = 0
    max_length: int = 0x100000
    record_size: Optional[Union[int, Tuple[int, ...]]] = None
    record_layout: str = "flexible"
    annex_ref: str = ""
    generation: str = "all"
    card_only: bool = False
    vu_only: bool = False
    signature_block: bool = False
    priority: int = 0
    dtypes: Optional[Tuple[int, ...]] = None
    parent_tags: Optional[Tuple[int, ...]] = None
    #: Card types (typeOfTachographCardId, first byte of EF
    #: Application_Identification 0501h: 1 driver, 2 workshop, 3 control,
    #: 4 company card) whose files this decoder reads. ``None``: every card.
    #: On any other card, or when the type is not known, the EF is not decoded.
    card_types: Optional[Tuple[int, ...]] = None


# Valid VU download section markers: a VU message is ``SID 0x76 + TREP``
# (Annex 1B App.7 for Gen1, Annex 1C App.7 for Gen2/2.2). A tag whose high byte
# is 0x76 is a VU container ONLY when its low byte (the TREP) is one of these
# defined markers. Any other 0x76xx tag (e.g. 0x7607 / 0x76AA) is NOT a
# container: its payload must be left untouched, otherwise the nested walk
# surfaces records smuggled inside a phantom container (XD-F1). The set is
# deliberately a superset of the registered VU container tags (0x7601-0x7606,
# 0x7621-0x7626, 0x7631-0x7636) so legitimate but unregistered markers such as
# TREP 0x25/0x35 TechnicalData keep being walked.
VU_TREP_MARKER_BYTES = frozenset({
    0x00, 0x01, 0x02, 0x03, 0x04, 0x05, 0x06,   # Gen1 + CardDownload / interface version
    0x11, 0x14,                                  # Gen1 sensor-specific requests
    0x21, 0x22, 0x23, 0x24, 0x25, 0x26,          # Gen2
    0x31, 0x32, 0x33, 0x34, 0x35, 0x36,          # Gen2.2
})


class DecoderRegistry:
    """Central registry of all known tag decoders with spec references."""

    _instance: Optional["DecoderRegistry"] = None
    _lock: threading.Lock = threading.Lock()

    def __init__(self):
        self._registry: Dict[int, TagDecoder] = {}
        self._by_tag: Dict[int, List[TagDecoder]] = {}
        self._container_tags: set = set()
        self._signature_tags: set = set()
        self._build()

    @classmethod
    def instance(cls) -> "DecoderRegistry":
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = cls()
        return cls._instance

    @classmethod
    def reset_instance(cls) -> None:
        with cls._lock:
            cls._instance = None

    def _build(self):
        from core import decoders
        from core.utils.constants import CVC_EFFECTIVE_DATE_TAG, CVC_EXPIRATION_DATE_TAG

        definitions = [

            # ── Generation 1 & 2 Common ──
            TagDecoder(0x0001, "VU_VehicleIdentification",
                       decoders.parse_vu_vehicle_identification,
                       annex_ref="Annex 1B §2.15", generation="G1", vu_only=True,
                       min_length=32, record_size=32),

            TagDecoder(0x0002, "EF_ICC",
                       decoders.parse_ef_icc,
                       annex_ref="Annex 1B §2.7", generation="G1", card_only=True,
                       min_length=4),

            TagDecoder(0x0005, "EF_IC",
                       decoders.parse_ef_ic,
                       annex_ref="Annex 1B §2.6", generation="G1", card_only=True,
                       min_length=2, record_size=8),

            TagDecoder(0x0100, "CardIssuerIdentification",
                       decoders.parse_card_issuer_identification,
                       annex_ref="Annex 1B §2.9", generation="G1", card_only=True,
                       min_length=20),

            TagDecoder(0x0101, "G2_CardIccIdentification",
                       decoders.parse_g2_card_icc_identification,
                       annex_ref="Annex 1C §2.23", generation="G2", card_only=True,
                       min_length=24),

            TagDecoder(0x0102, "G2_CardIdentification",
                       decoders.parse_card_identification,
                       annex_ref="Annex 1B §2.15", generation="G2", card_only=True,
                       min_length=65, record_size=65),

            TagDecoder(0x0201, "G2_DriverCardHolderIdentification",
                       decoders.parse_driver_card_holder_identification,
                       annex_ref="Annex 1B §2.17", generation="all",
                       min_length=78, record_size=78),

            TagDecoder(0x2020, "CompanyHolderData",
                       decoders.parse_company_holder_data,
                       annex_ref="Annex 1B", generation="G1",
                       min_length=10),

            TagDecoder(0x0501, "G1_DriverCardApplicationIdentification",
                       decoders.parse_g1_app_identification,
                       annex_ref="Annex 1B §2.28", generation="G1", card_only=True,
                       # "flat" (exact bare-record match), not the "flexible"
                       # default: unlike 0x0505/0x050C, this EF carries NO
                       # 2-byte pointer prefix (the decoder reads val[0]
                       # directly), so "flexible"'s is_pointer_prefixed
                       # check wrongly let length=19 (2+17) through as if it
                       # were a shifted/offset record -- same class of gap
                       # for every length in is_documented_partial's window
                       # (11-16B), accepted with no warning (refutation
                       # leg, Batch 2 A-F2).
                       min_length=10, record_size=(10, 17), record_layout="flat"),

            TagDecoder(0x0502, "G1_EventsData",
                       decoders.parse_g1_events_data,
                       annex_ref="Annex 1B §2.20", generation="G1", card_only=True,
                       min_length=24),

            TagDecoder(0x0503, "G1_FaultsData",
                       decoders.parse_g1_faults_data,
                       annex_ref="Annex 1B §2.21", generation="G1", card_only=True,
                       min_length=24),

            TagDecoder(0x0504, "G1_DriverActivityData",
                       decoders.parse_cyclic_buffer_activities,
                       annex_ref="Annex 1B §2.32", generation="G1", card_only=True,
                       min_length=16),

            TagDecoder(0x0505, "G1_VehiclesUsed",
                       decoders.parse_g1_vehicles_used,
                       annex_ref="Annex 1B §2.19", generation="G1", card_only=True,
                       min_length=4, record_size=(31, 48, 35)),

            TagDecoder(0x0506, "G1_Places",
                       decoders.parse_g1_places,
                       annex_ref="Annex 1B §2.22", generation="G1", card_only=True,
                       min_length=10),

            TagDecoder(0x0507, "G1_CurrentUsage",
                       decoders.parse_g1_current_usage,
                       annex_ref="Annex 1B §2.23", generation="G1", card_only=True,
                       min_length=19, record_size=19),

            TagDecoder(0x0508, "G1_ControlActivityData",
                       decoders.parse_control_activity_data,
                       annex_ref="Annex 1B §2.23", generation="G1", card_only=True,
                       min_length=46, record_size=46),

            TagDecoder(0x0509, "VuCardRecord",
                       decoders.parse_g2_vu_record,
                       annex_ref="Annex 1C §4.5.3.2.8", generation="G2",
                       vu_only=True, priority=1),

            TagDecoder(0x050A, "VuCardIWRecord",
                       decoders.parse_g2_vu_record,
                       annex_ref="Annex 1C §4.5.3.2.9", generation="G2",
                       vu_only=True, priority=1),

            TagDecoder(0x050B, "VuDownloadablePeriod",
                       decoders.parse_g2_vu_record,
                       annex_ref="Annex 1C §4.5.3.2.10", generation="G2",
                       vu_only=True, priority=1),

            # Card EF identifiers (Annex IC, 4.3/4.4 workshop and control card
            # applications): 050Ah is EF Calibration of a workshop card and
            # 050Ch EF Controller_Activity_Data of a control card. 050Ch used to
            # be registered as calibration data for every file kind (F09).
            TagDecoder(0x050A, "Calibration",
                       decoders.parse_workshop_card_calibration,
                       annex_ref="Annex IC 4.3 (EF Calibration, WorkshopCardCalibrationData)",
                       generation="all", card_only=True, card_types=(0x02,),
                       # header (3 in G1, 4 in G2) + one 105/168-byte record
                       min_length=3 + 105),

            TagDecoder(0x050C, "ControllerActivityData",
                       decoders.parse_controller_activity_data,
                       annex_ref="Annex IC 4.4 (EF Controller_Activity_Data)",
                       generation="all", card_only=True, card_types=(0x03,),
                       min_length=2 + 46, record_size=46, record_layout="pointer"),

            TagDecoder(0x050D, "VuTimeAdjustmentData",
                       decoders.parse_g2_vu_record,
                       annex_ref="Annex 1C §4.5.3.2.12", generation="G2",
                       vu_only=True, priority=1),

            TagDecoder(0x050E, "G1_CardDownload",
                       decoders.parse_card_download,
                       annex_ref="Annex 1B §2.18", generation="G1", card_only=True,
                       min_length=4),

            TagDecoder(0x050F, "VuCompanyLocksData",
                       decoders.parse_g2_vu_record,
                       annex_ref="Annex 1C §4.5.3.2.13", generation="G2",
                       vu_only=True, priority=1),

            TagDecoder(0x0510, "SensorPairedData",
                       decoders.parse_g2_vu_record,
                       annex_ref="Annex 1C §4.5.3.2.14", generation="G2",
                       vu_only=True, priority=1),

            TagDecoder(0x0511, "SensorExternalGNSSCoupledData",
                       decoders.parse_g2_vu_record,
                       annex_ref="Annex 1C §4.5.3.2.15", generation="G2",
                       vu_only=True, priority=1),

            TagDecoder(0x0512, "VuITSConsentData",
                       decoders.parse_g2_vu_record,
                       annex_ref="Annex 1C §4.5.3.2.16", generation="G2",
                       vu_only=True, priority=1),

            TagDecoder(0x0520, "G1_Identification",
                       decoders.parse_g1_identification,
                       annex_ref="Annex 1B §2.15+§2.17", generation="G1", card_only=True,
                       min_length=65, record_size=143),

            TagDecoder(0x0521, "G1_DrivingLicenceInfo",
                       decoders.parse_g1_driving_licence,
                       annex_ref="Annex 1B §2.26", generation="G1", card_only=True,
                       min_length=53, record_size=53),

            TagDecoder(0x0522, "G1_SpecificConditions",
                       decoders.parse_specific_conditions,
                       annex_ref="Annex 1B §2.27", generation="G1", card_only=True,
                       min_length=8),

            TagDecoder(0x0523, "G2_VehicleUnitsUsed",
                       decoders.parse_card_vehicle_units,
                       annex_ref="Annex 1C §2.39", generation="G2", card_only=True,
                       min_length=12, record_size=10),

            TagDecoder(0x0524, "G2_GNSSPlaces",
                        decoders.parse_card_gnss_places,
                        annex_ref="Annex 1C §2.78", generation="G2", card_only=True,
                        min_length=20, record_size=(18, 19)),

            TagDecoder(0x0206, "VU_ActivityDailyRecord",
                        decoders.parse_cyclic_buffer_activities,
                        annex_ref="Annex 1C", generation="G2",
                        min_length=100),

            # ── G2.2 card EF payloads (flat records, not BER containers) ──
            # Fixed per Batch 3 (A-F4/D2-001/D2-002/CARD-G22-FID): the FID
            # map below was wrong for every tag 0x0525-0x0530. Verified
            # independently against the TCS_152 table and the reference Go
            # implementation (tachoparser/pkg/decoder/definitions.go). The old
            # 0x0529 "LoadSensorData" name does not exist in Annex 1C or the
            # reference implementation; 0x0529 is CardLoadUnloadOperations
            # (it IS registered here, on the card side).
            TagDecoder(0x0525, "G22_DriverCardApplicationIdentificationV2",
                        decoders.parse_g22_driver_card_application_identification_v2,
                        annex_ref="Annex 1C §2.61a", generation="G2.2",
                        card_only=True, min_length=10, record_size=10, record_layout="flat"),

            TagDecoder(0x0526, "G22_CardPlaceAuthDailyWorkPeriod",
                          decoders.parse_g22_place_auth_daily_work_period,
                          annex_ref="Annex 1C §§2.116a-2.116b", generation="G2.2",
                          card_only=True, min_length=7, record_size=5, record_layout="pointer"),

            TagDecoder(0x0527, "G22_GNSSAuthAccumulatedDriving",
                         decoders.parse_g22_gnss_auth_accumulated_driving,
                         annex_ref="Annex 1C §§2.79a-2.79b", generation="G2.2",
                         card_only=True, min_length=7, record_size=5, record_layout="pointer"),

            TagDecoder(0x0528, "G22_CardBorderCrossings",
                        decoders.parse_g22_border_crossings,
                        annex_ref="Annex 1C §§2.11a-2.11b", generation="G2.2",
                        card_only=True, min_length=19, record_size=17, record_layout="pointer"),

            TagDecoder(0x0529, "G22_CardLoadUnloadOperations",
                        decoders.parse_g22_load_unload_operations,
                        annex_ref="Annex 1C §§2.24c-2.24d", generation="G2.2",
                        card_only=True, min_length=22, record_size=20, record_layout="pointer"),

            TagDecoder(0x0530, "G22_CardLoadTypeEntries",
                        decoders.parse_g22_load_type_entries,
                          annex_ref="Annex 1C §§2.24a-2.24b", generation="G2.2",
                         card_only=True, min_length=7, record_size=5, record_layout="pointer"),

            TagDecoder(0x0225, "G22_VU_GNSSADRecord",
                       decoders.parse_g22_gnss_accumulated_driving,
                       annex_ref="Annex 1C (Reg. EU 2021/1228)", generation="G2.2",
                       vu_only=True, container=True),

            TagDecoder(0x0226, "G22_VU_LoadUnloadRecord",
                       decoders.parse_g22_load_unload_operations,
                       annex_ref="Annex 1C (Reg. EU 2021/1228)", generation="G2.2",
                       vu_only=True, container=True),

            TagDecoder(0x0227, "G22_VU_TrailerRecord",
                       decoders.parse_g22_trailer_registrations,
                       annex_ref="Annex 1C (Reg. EU 2021/1228)", generation="G2.2",
                       vu_only=True, container=True),

            TagDecoder(0x0228, "G22_VU_BorderCrossingRecord",
                       decoders.parse_g22_border_crossings,
                       annex_ref="Annex 1C (Reg. EU 2021/1228)", generation="G2.2",
                       vu_only=True, container=True),

            TagDecoder(0x0222, "EF_GNSS_Places",
                       decoders.parse_g22_gnss_enhanced_places,
                       annex_ref="Annex 1C GNSS", generation="G2",
                       min_length=14),

            TagDecoder(0x0223, "EF_GNSS_Accumulated_Position",
                       decoders.parse_g22_gnss_accumulated_driving,
                       annex_ref="Annex 1C GNSS", generation="G2",
                       min_length=16),

            # ── G2.2 VU Record Tags ──
            TagDecoder(0x052B, "VuControllerIdentification",
                       decoders.parse_g2_vu_record,
                       annex_ref="Annex 1C (Reg. EU 2021/1228)", generation="G2.2",
                       vu_only=True, priority=1),

            TagDecoder(0x052C, "VuDetailedSpeedData",
                        decoders.parse_g2_vu_record,
                        annex_ref="Annex 1C §2.190", generation="G2",
                        vu_only=True, priority=1),

            TagDecoder(0x052D, "VuOverSpeedingEventData",
                        decoders.parse_g2_vu_record,
                        annex_ref="Annex 1C §2.215", generation="G2",
                        vu_only=True, priority=1, record_size=32),

            TagDecoder(0x052E, "VuOverSpeedingControlData",
                        decoders.parse_g2_vu_record,
                        annex_ref="Annex 1C §2.212", generation="G2",
                        vu_only=True, priority=1, record_size=9),

            TagDecoder(0x052F, "VuTimeAdjustmentGNSSRecord",
                        decoders.parse_g2_vu_record,
                        annex_ref="Annex 1C §2.230", generation="G2",
                        vu_only=True, priority=1, record_size=8),

            TagDecoder(0x0530, "VuPowerSupplyInterruptionData",
                        decoders.parse_g2_vu_record,
                        annex_ref="Annex 1C §2.240", generation="G2",
                        vu_only=True, priority=1, record_size=87),

            TagDecoder(0x0531, "VuSensorFaultData",
                        decoders.parse_g2_vu_record,
                        annex_ref="Annex 1C", generation="G2",
                        vu_only=True, priority=1, record_size=90),

            TagDecoder(0x0532, "G22_SensorExternalGNSSCoupledData",
                        decoders.parse_g2_vu_record,
                        annex_ref="Annex 1C §2.242", generation="G2",
                        vu_only=True, priority=1),

            TagDecoder(0x0533, "G22_SensorPairedData",
                        decoders.parse_g2_vu_record,
                        annex_ref="Annex 1C §2.243", generation="G2",
                        vu_only=True, priority=1),

            # ── G1 VU Containers ──
            TagDecoder(0x7601, "G1_VU_TechnicalData",
                       decoders.parse_g1_vu_overview,
                       annex_ref="Annex 1B §4.5.3.2.2", generation="G1",
                       vu_only=True, container=True, min_length=200),

            TagDecoder(0x7602, "G1_VU_Activities",
                       annex_ref="Annex 1B §4.5.3.2.3", generation="G1",
                       vu_only=True, container=True),

            TagDecoder(0x7603, "G1_VU_EventsFaults",
                       annex_ref="Annex 1B §4.5.3.2.4", generation="G1",
                       vu_only=True, container=True),

            TagDecoder(0x7604, "G1_VU_Speed",
                       annex_ref="Annex 1B §4.5.3.2.5", generation="G1",
                       vu_only=True, container=True),

            TagDecoder(0x7605, "G1_VU_TechnicalData",
                       annex_ref="Annex 1B §4.5.3.2.2", generation="G1",
                       vu_only=True, container=True),

            TagDecoder(0x7606, "G1_VU_CardDownload",
                       annex_ref="Annex 1B §4.5.3.2.6", generation="G1",
                       vu_only=True, container=True),

            # ── G2 VU Containers ──
            TagDecoder(0x7621, "G2_ApplicationContainer",
                       annex_ref="Annex 1C §4.5.3.2", generation="G2",
                       vu_only=True, container=True),

            TagDecoder(0x7622, "G2_VU_Activities",
                       annex_ref="Annex 1C §4.5.3.2.3", generation="G2",
                       vu_only=True, container=True),

            TagDecoder(0x7623, "G2_VU_EventsFaults",
                       annex_ref="Annex 1C §4.5.3.2.4", generation="G2",
                       vu_only=True, container=True),

            TagDecoder(0x7624, "G2_VU_Speed",
                       annex_ref="Annex 1C §4.5.3.2.5", generation="G2",
                       vu_only=True, container=True),

            TagDecoder(0x7D21, "G2_SecurityContainer",
                       annex_ref="Annex 1C §4.5.3.2.7", generation="G2",
                       container=True),

            TagDecoder(0xAD21, "G2_SecurityContainer",
                       annex_ref="Annex 1C §4.5.3.2.7", generation="G2",
                       container=True),

            # ── G2.2 Containers ──
            TagDecoder(0x7631, "G22_ApplicationContainer",
                       annex_ref="Annex 1C (Reg. EU 2021/1228)", generation="G2.2",
                       vu_only=True, container=True),

            TagDecoder(0x7632, "G22_VU_Activities",
                       annex_ref="Annex 1C (Reg. EU 2021/1228)", generation="G2.2",
                       vu_only=True, container=True),

            TagDecoder(0x7633, "G22_VU_EventsFaults",
                       annex_ref="Annex 1C (Reg. EU 2021/1228)", generation="G2.2",
                       vu_only=True, container=True),

            # Compatibility container entry only: TREP '34'H has no transfer
            # definition (DDP_011/DDP_032 prescribe '24'H for detailed speed), so
            # this tag never reaches the RecordArray walk, which rejects the
            # alias. The name/annex reference describe the *speed container* the
            # tag was observed to carry, not a sanctioned TREP.
            TagDecoder(0x7634, "G22_VU_Speed",
                       annex_ref="Annex 1C (Reg. EU 2021/1228)", generation="G2.2",
                       vu_only=True, container=True),

            TagDecoder(0x7F21, "G22_CardCertificateContainer",
                       annex_ref="Annex 1C (Reg. EU 2021/1228)", generation="G2.2",
                       container=True),

            TagDecoder(0x7F4E, "G22_SecurityContainer",
                       annex_ref="Annex 1C (Reg. EU 2021/1228)", generation="G2.2",
                       container=True),

            # ── Certificate Tags ──
            TagDecoder(0xC100, "G1_CardCertificate",
                       decoders.parse_certificate,
                       annex_ref="Annex 1B §2.29", generation="G1",
                       signature_block=True, record_size=194),

            # In the generation-2 DF (type byte 02h) the same FID is the CardMA
            # certificate (TCS_152): a CVC whose length follows the key
            # profile, never the 194-byte generation-1 block (issue #140).
            TagDecoder(0xC100, "G2_CardMACertificate",
                       decoders.parse_certificate,
                       annex_ref="Annex 1C Appendix 2 TCS_152", generation="G2",
                       signature_block=True, dtypes=(0x02,)),

            # C108h is the CA certificate FID in both generations: the flat
            # 194-byte ISO 9796-2 RSA block in the generation-1 DF, a CVC
            # (0x7F21) or DER X.509 certificate in the generation-2 DF, whose
            # length follows the key profile and is not 194 bytes. Pinning
            # record_size=194 here made the payload gate drop every genuine
            # generation-2 CA certificate; parse_certificate decides the form
            # from the payload itself and ignores anything that is neither.
            TagDecoder(0xC108, "G1_CA_Certificate",
                       decoders.parse_certificate,
                       annex_ref="Annex 1B §2.30", generation="G1",
                       signature_block=True),

            TagDecoder(0xC101, "G2_CardCertificate",
                       decoders.parse_certificate,
                       annex_ref="Annex 1C §2.30", generation="G2",
                       signature_block=True),

            TagDecoder(0xC109, "G2_CA_Certificate",
                       decoders.parse_certificate,
                       annex_ref="Annex 1C §2.31", generation="G2",
                       signature_block=True),

            # Same generation-1/generation-2 length caveat as 0xC108h above.
            TagDecoder(0x0103, "G2_CardCertificate",
                       decoders.parse_certificate,
                       annex_ref="Annex 1C §2.30", generation="G2",
                       signature_block=True),

            TagDecoder(0x0104, "G2_MemberStateCertificate",
                       decoders.parse_certificate,
                       annex_ref="Annex 1C §2.31", generation="G2",
                       signature_block=True),

            # Legacy compatibility aliases retained only so raw bytes carrying
            # these non-normative FIDs reach the certificate inspector. TCS_152
            # lists C100/CardMA, C101/CardSign, C108/CA and C109/Link for G2
            # (including V2); C102/C10A are NOT native Annex 1C certificate
            # FIDs and their provenance is unverified, so they must not be
            # treated as card/CA certificates by the chain validator.
            TagDecoder(0xC102, "G22_CardCertificate_Legacy",
                       decoders.parse_certificate,
                       annex_ref="Unverified compatibility alias (not Annex 1C)",
                       generation="G2.2", signature_block=True),

            TagDecoder(0xC10A, "G22_CA_Certificate_Legacy",
                       decoders.parse_certificate,
                       annex_ref="Unverified compatibility alias (not Annex 1C)",
                       generation="G2.2", signature_block=True),

            # ── G2.2 Certificate Profile ──
            TagDecoder(0x42, "CertificateProfileIdentifier",
                       decoders.parse_g22_certificate_profile,
                       annex_ref="Annex 1C §2.80", generation="G2.2",
                       min_length=2),

            TagDecoder(0x4208, "G22_CertificateProfileIdentifier",
                       decoders.parse_g22_certificate_profile,
                       annex_ref="Annex 1C (Reg. EU 2021/1228)", generation="G2.2",
                       min_length=2),

            # ── BER-TLV Sub-tags (G2.2 certificate internals) ──
            TagDecoder(0x5F29, "G22_CardIssuingMemberState",
                       decoders.parse_g22_certificate_subtag,
                       annex_ref="Annex 1C §2.24", generation="G2.2",
                       min_length=1),

            TagDecoder(0x5F4C, "G22_CardExtendedSerialNumber",
                       decoders.parse_g22_certificate_subtag,
                       annex_ref="Annex 1C §2.23", generation="G2.2"),

            TagDecoder(0x5F20, "G22_CardHolderName",
                       decoders.parse_g22_certificate_subtag,
                       annex_ref="Annex 1C §2.17", generation="G2.2"),

            TagDecoder(CVC_EFFECTIVE_DATE_TAG, "G22_CardEffectiveDate",
                        decoders.parse_g22_certificate_subtag,
                        annex_ref="Annex 1C §2.24", generation="G2.2"),

            TagDecoder(CVC_EXPIRATION_DATE_TAG, "G22_CardExpiryDate",
                        decoders.parse_g22_certificate_subtag,
                        annex_ref="Annex 1C §2.24", generation="G2.2"),

            TagDecoder(0x5F37, "G22_CertificateSignature",
                       decoders.parse_certificate_signature,
                       annex_ref="Annex 1C §2.31", generation="G2.2"),

            TagDecoder(0x7F49, "G22_PublicKeyInfo",
                       decoders.parse_public_key_info,
                       annex_ref="Annex 1C §2.30", generation="G2.2"),

            TagDecoder(0x960F, "G22_GNSS_Auth_Data",
                       decoders.parse_g22_auth_subtag,
                       annex_ref="Not found in Annex 1C (unverified)", generation="G2.2"),

            TagDecoder(0x6399, "G22_Load_Unload_Auth",
                       decoders.parse_g22_auth_subtag,
                       annex_ref="Not found in Annex 1C (unverified)", generation="G2.2"),
        ]

        for d in definitions:
            self.register_decoder(d)

    def register_decoder(self, decoder: TagDecoder) -> None:
        """Register a decoder, preserving all context-specific variants.

        ``_registry`` remains the legacy tag-only index for callers that only
        need one representative definition. ``_by_tag`` stores every variant so
        context-aware lookup can distinguish card/VU, generation, dtype and
        parent-container collisions.
        """
        self._by_tag.setdefault(decoder.tag, []).append(decoder)
        current = self._registry.get(decoder.tag)
        if current is None or decoder.priority > current.priority:
            self._registry[decoder.tag] = decoder
        if decoder.container or (decoder.tag & 0xFF00) == 0x7600:
            self._container_tags.add(decoder.tag)
        if decoder.signature_block:
            self._signature_tags.add(decoder.tag)

    def get_decoder(
        self,
        tag: int,
        *,
        generation: Optional[str] = None,
        is_vu: Optional[bool] = None,
        dtype: Optional[int] = None,
        parent_tag: Optional[int] = None,
    ) -> Optional[TagDecoder]:
        """Return the best decoder for *tag* in the supplied context.

        When supplied, generation is a hard compatibility filter: an exact
        generation match, an ``all`` decoder, or a G2 decoder for G2.2 input is
        allowed. Legacy callers that omit generation retain tag-only selection.
        Scope, dtype and parent constraints are also hard filters when a decoder
        declares them because those dimensions identify different payload layouts.
        """
        candidates = list(self._by_tag.get(tag, ()))
        if not candidates:
            return None

        if is_vu is not None:
            candidates = [d for d in candidates
                          if not ((d.card_only and is_vu) or (d.vu_only and not is_vu))]
            if not candidates:
                return None

        if generation is not None and generation != "G1":
            candidates = [d for d in candidates
                          if d.generation == generation
                          or d.generation == "all"
                          or (generation == "G2.2" and d.generation == "G2")]
            if not candidates:
                return None

        if dtype is not None:
            dtype_matches = [d for d in candidates if d.dtypes is None or dtype in d.dtypes]
            if not dtype_matches:
                return None
            candidates = dtype_matches

        if parent_tag is not None:
            parent_matches = [d for d in candidates if d.parent_tags is None or parent_tag in d.parent_tags]
            if not parent_matches:
                return None
            candidates = parent_matches

        return max(candidates, key=lambda d: self._context_score(d, generation, dtype, parent_tag))

    def _context_score(
        self,
        decoder: TagDecoder,
        generation: Optional[str],
        dtype: Optional[int],
        parent_tag: Optional[int],
    ) -> Tuple[int, int, int, int]:
        gen_score = 0
        if generation:
            # Generation compatibility is filtered by get_decoder; score the
            # remaining exact, universal, and G2-to-G2.2 fallback variants.
            if decoder.generation == generation:
                gen_score = 30
            elif decoder.generation == "all":
                gen_score = 20
            elif generation == "G2.2" and decoder.generation == "G2":
                gen_score = 10
        dtype_score = 1 if dtype is not None and decoder.dtypes and dtype in decoder.dtypes else 0
        parent_score = 1 if parent_tag is not None and decoder.parent_tags and parent_tag in decoder.parent_tags else 0
        return (parent_score, dtype_score, gen_score, decoder.priority)

    def is_container(
        self,
        tag: int,
        *,
        generation: Optional[str] = None,
        is_vu: Optional[bool] = None,
        dtype: Optional[int] = None,
        parent_tag: Optional[int] = None,
    ) -> bool:
        dec = self.get_decoder(tag, generation=generation, is_vu=is_vu,
                               dtype=dtype, parent_tag=parent_tag)
        if dec and dec.container:
            return True
        if (tag & 0xFF00) == 0x7600:
            # Wildcard VU container: honour only registered container tags or
            # the defined ``0x76 + TREP`` markers. An unregistered 0x76xx tag
            # is not a container, so the nested walk must not descend into it.
            return tag in self._container_tags or (tag & 0x00FF) in VU_TREP_MARKER_BYTES
        return False

    def is_signature(
        self,
        tag: int,
        *,
        generation: Optional[str] = None,
        is_vu: Optional[bool] = None,
        dtype: Optional[int] = None,
        parent_tag: Optional[int] = None,
    ) -> bool:
        dec = self.get_decoder(tag, generation=generation, is_vu=is_vu,
                               dtype=dtype, parent_tag=parent_tag)
        return bool(dec and dec.signature_block)

    def get_all_tags(self) -> List[int]:
        return sorted(self._registry.keys())

    def get_tag_names(self) -> Dict[int, str]:
        """Return the authoritative display name for each registered tag."""
        return {tag: decoder.name for tag, decoder in self._registry.items()}

    def iter_decoders(self) -> List[TagDecoder]:
        """Return every registered decoder variant in deterministic order."""
        return [d for tag in sorted(self._by_tag) for d in self._by_tag[tag]]

    def get_unhandled_tags(self, seen_tags: set) -> List[TagDecoder]:
        """Return tag decoders in registry that weren't dispatched."""
        return [d for t in sorted(self._by_tag) for d in self._by_tag[t] if t not in seen_tags]

    def get_spec_ref(self, tag: int) -> str:
        dec = self._registry.get(tag)
        return dec.annex_ref if dec else ""

    def get_by_generation(self, generation: str) -> List[TagDecoder]:
        return [d for d in self.iter_decoders()
                if d.generation == generation or d.generation == "all"]

    def get_containers(self) -> List[TagDecoder]:
        return [d for d in self.iter_decoders() if d.container]

    def get_prioritized(self) -> List[TagDecoder]:
        return sorted(self.iter_decoders(), key=lambda d: (-d.priority, d.tag))

    def __len__(self) -> int:
        return len(self._registry)

    def __contains__(self, tag: int) -> bool:
        return tag in self._registry
