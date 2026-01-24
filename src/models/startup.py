"""Pydantic models for TrustMRR startup data."""

from datetime import datetime
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field, computed_field


class Category(str, Enum):
    """TrustMRR category taxonomy."""

    AI = "ai"
    SAAS = "saas"
    DEVELOPER_TOOLS = "developer-tools"
    ECOMMERCE = "ecommerce"
    MARKETING = "marketing"
    PRODUCTIVITY = "productivity"
    FINANCE = "finance"
    EDUCATION = "education"
    HEALTH = "health"
    ENTERTAINMENT = "entertainment"
    SOCIAL = "social"
    OTHER = "other"


class Recommendation(str, Enum):
    """Strategic action recommendations."""

    REPLICATE = "replicate"  # Build a direct clone
    IMPROVE = "improve"  # Build with significant enhancements
    PIVOT = "pivot"  # Take the core idea in a different direction
    ACQUIRE = "acquire"  # Purchase the startup
    PASS = "pass"  # Not worth pursuing


class PricingTier(BaseModel):
    """Pricing tier information."""

    name: str
    price_cents: int  # Price in cents to avoid floating-point issues
    interval: str = "month"  # month, year, one-time
    features: list[str] = Field(default_factory=list)

    @computed_field
    @property
    def price_dollars(self) -> float:
        """Computed price in dollars for display."""
        return self.price_cents / 100.0


class BusinessInfo(BaseModel):
    """Optional business details."""

    description: Optional[str] = None
    value_proposition: Optional[str] = None
    founder: Optional[str] = None
    country: Optional[str] = None
    founded_date: Optional[str] = None


class EvaluationScores(BaseModel):
    """Evaluation scores (1-10) with weighted overall."""

    market_size: int = Field(ge=1, le=10)
    competition: int = Field(ge=1, le=10)
    replicability: int = Field(ge=1, le=10)
    growth_potential: int = Field(ge=1, le=10)
    value_for_money: Optional[int] = Field(default=None, ge=1, le=10)

    @computed_field
    @property
    def overall(self) -> float:
        """Weighted overall score."""
        scores = [
            self.market_size * 0.25,
            self.competition * 0.20,
            self.replicability * 0.20,
            self.growth_potential * 0.25,
        ]

        # Add value_for_money if available (10% weight)
        if self.value_for_money is not None:
            scores.append(self.value_for_money * 0.10)
            return sum(scores) / 1.0
        else:
            # Redistribute weights if value_for_money is missing
            return sum(scores) / 0.9


class StartupData(BaseModel):
    """Core startup data model."""

    slug: str
    name: str
    url: str
    revenue_30d_cents: Optional[int] = None
    mrr_cents: Optional[int] = None
    asking_price_cents: Optional[int] = None
    categories: list[Category] = Field(default_factory=list)
    pricing_tiers: list[PricingTier] = Field(default_factory=list)
    tech_stack: list[str] = Field(default_factory=list)
    business_info: Optional[BusinessInfo] = None
    is_for_sale: bool = False
    scraped_at: datetime = Field(default_factory=datetime.utcnow)

    @computed_field
    @property
    def revenue_30d_dollars(self) -> Optional[float]:
        """30-day revenue in dollars."""
        return (
            self.revenue_30d_cents / 100.0
            if self.revenue_30d_cents is not None
            else None
        )

    @computed_field
    @property
    def mrr_dollars(self) -> Optional[float]:
        """MRR in dollars."""
        return self.mrr_cents / 100.0 if self.mrr_cents is not None else None

    @computed_field
    @property
    def asking_price_dollars(self) -> Optional[float]:
        """Asking price in dollars."""
        return (
            self.asking_price_cents / 100.0
            if self.asking_price_cents is not None
            else None
        )

    @computed_field
    @property
    def revenue_multiple(self) -> Optional[float]:
        """Calculate asking price / MRR multiple."""
        if (
            self.asking_price_cents is not None
            and self.mrr_cents is not None
            and self.mrr_cents > 0
        ):
            return self.asking_price_cents / self.mrr_cents
        return None


class Evaluation(BaseModel):
    """Agent's analysis and recommendation."""

    startup_slug: str
    scores: EvaluationScores
    recommendation: Recommendation
    reasoning: str
    opportunities: list[str] = Field(
        default_factory=list
    )  # Specific improvement opportunities
    risks: list[str] = Field(default_factory=list)  # Potential risks or concerns
    confidence: float = Field(ge=0.0, le=1.0, default=0.7)  # Confidence in evaluation
    evaluated_at: datetime = Field(default_factory=datetime.utcnow)


class ScrapeResult(BaseModel):
    """Wrapper for scraping operations with error handling."""

    success: bool
    startup_data: Optional[StartupData] = None
    error_message: Optional[str] = None
    source_url: Optional[str] = None
