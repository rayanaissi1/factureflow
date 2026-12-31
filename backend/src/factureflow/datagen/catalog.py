"""Fournisseurs et articles entièrement fictifs."""

from dataclasses import dataclass
from decimal import Decimal

from factureflow.domain.models import Language


@dataclass(frozen=True)
class Article:
    sku: str
    label_fr: str
    label_ar: str
    min_price: int
    max_price: int
    vat_rate: Decimal = Decimal("20")

    def label(self, language: Language) -> str:
        return self.label_ar if language is Language.ARABIC else self.label_fr


@dataclass(frozen=True)
class SupplierProfile:
    ice: str
    name: str
    rib: str
    email: str
    city: str
    language: Language
    category: str


def _article(number: int, fr: str, ar: str, low: int, high: int, vat: str = "20") -> Article:
    return Article(f"ART-{number}", fr, ar, low, high, Decimal(vat))


CATALOG: dict[str, list[Article]] = {
    "bureau": [
        _article(1001, "Ramette papier A4 80 g", "رزمة ورق A4", 35, 55),
        _article(1002, "Cartouche d'encre noire", "خرطوشة حبر أسود", 180, 420),
        _article(1003, "Chaise de bureau ergonomique", "كرسي مكتب مريح", 850, 1900),
        _article(1004, "Classeur à levier", "ملف أرشيف", 18, 35),
        _article(1005, "Lampe de bureau LED", "مصباح مكتب", 140, 320),
    ],
    "informatique": [
        _article(2001, "Ordinateur portable 14 pouces", "حاسوب محمول", 5200, 9800),
        _article(2002, "Écran 24 pouces", "شاشة حاسوب", 1100, 2100),
        _article(2003, "Clavier sans fil", "لوحة مفاتيح لاسلكية", 150, 380),
        _article(2004, "Onduleur 1500 VA", "مزود طاقة احتياطي", 1200, 2400),
        _article(2005, "Câble réseau cat. 6 (10 m)", "كابل شبكة", 45, 90),
    ],
    "batiment": [
        _article(3001, "Ciment CPJ 45 (sac 50 kg)", "كيس إسمنت", 65, 85),
        _article(3002, "Peinture acrylique 20 L", "طلاء أكريليك", 380, 720),
        _article(3003, "Carrelage grès 60x60 (m²)", "بلاط سيراميك", 90, 210),
        _article(3004, "Tube PVC 110 mm", "أنبوب بلاستيكي", 48, 95),
        _article(3005, "Panneau électrique", "لوحة كهربائية", 900, 2600),
    ],
    "restauration": [
        _article(4001, "Plateau repas", "وجبة غداء", 60, 130, "10"),
        _article(4002, "Pause café par personne", "استراحة قهوة", 30, 65, "10"),
        _article(4003, "Eau minérale (pack de 12)", "عبوة ماء معدني", 28, 48),
        _article(4004, "Location de vaisselle", "كراء أواني", 250, 900),
    ],
}


def _supplier(
    index: int, name: str, city: str, language: Language, category: str
) -> SupplierProfile:
    return SupplierProfile(
        # Préfixe 000 et code banque 999 : ces identifiants n'existent pas.
        ice=f"0009{index:05d}0000{index % 97:02d}",
        name=name,
        rib=f"999780{index:04d}{index * 7919:012d}{(index * 13) % 97:02d}",
        email=f"facturation@fournisseur{index:02d}.example",
        city=city,
        language=language,
        category=category,
    )


FR, AR = Language.FRENCH, Language.ARABIC

SUPPLIERS: list[SupplierProfile] = [
    _supplier(1, "Bureau Fictif Atlas SARL", "Rabat", FR, "bureau"),
    _supplier(2, "Papeterie Démo du Bouregreg", "Salé", FR, "bureau"),
    _supplier(3, "Infotech Exemple SA", "Casablanca", FR, "informatique"),
    _supplier(4, "Réseaux Test Maroc SARL", "Tanger", FR, "informatique"),
    _supplier(5, "Matériaux Imaginaires du Souss", "Agadir", FR, "batiment"),
    _supplier(6, "Traiteur Modèle Agdal", "Rabat", FR, "restauration"),
    _supplier(7, "شركة المكتب النموذجي", "الرباط", AR, "bureau"),
    _supplier(8, "مؤسسة الحاسوب التجريبية", "الدار البيضاء", AR, "informatique"),
    _supplier(9, "شركة البناء الافتراضية", "مراكش", AR, "batiment"),
    _supplier(10, "مطعم الضيافة التجريبي", "فاس", AR, "restauration"),
]

# Absent du référentiel : sert au scénario du fournisseur inconnu.
UNREGISTERED_SUPPLIERS: dict[Language, SupplierProfile] = {
    FR: _supplier(91, "Négoce Inconnu Express", "Casablanca", FR, "bureau"),
    AR: _supplier(92, "شركة التوريد المجهولة", "طنجة", AR, "bureau"),
}
