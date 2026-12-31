"""Bedrock region resolver service."""

from functools import lru_cache
import re
from app.models.bedrock import (
    REGION_PREFIX_MAP,
    ANTHROPIC_MODELS,
    RegionPrefix,
    RegionInfo,
    ModelResolveResponse,
)


class BedrockResolverService:
    """Service for resolving Bedrock inference profile identifiers by region."""

    INFERENCE_PROFILE_ONLY_REGIONS = {"ap-southeast-2", "ap-southeast-4"}

    def get_region_prefix(self, region: str) -> RegionPrefix:
        """Get geographic prefix for AWS region."""
        return REGION_PREFIX_MAP.get(region.lower(), RegionPrefix.US)

    def get_region_info(self, region: str) -> RegionInfo:
        """Get region capabilities and prefix info."""
        region_lower = region.lower()
        prefix = self.get_region_prefix(region_lower)

        requires_inference_profile = region_lower in self.INFERENCE_PROFILE_ONLY_REGIONS

        return RegionInfo(
            region=region_lower,
            prefix=prefix.value,
            supports_on_demand=not requires_inference_profile,
            supports_inference_profiles=True,
            inference_profile_prefix=f"{prefix.value}.anthropic",
        )

    @lru_cache(maxsize=256)
    def _extract_base_model(self, foundation_model_id: str) -> tuple[str, str | None]:
        """Extract base model name and version from foundation model ID.

        Returns (base_model, version) where version includes the full version suffix.
        Supported formats:
        - v1:0, v2:0  (with colon-zero suffix)
        - v1, v2      (without colon-zero suffix)

        Examples:
        - "anthropic.claude-3-5-sonnet-20241022-v2:0" -> ("claude-3-5-sonnet", "v2:0")
        - "anthropic.claude-3-5-sonnet-20241022-v2"   -> ("claude-3-5-sonnet", "v2")
        - "anthropic.claude-3-opus-20240229-v1:0"     -> ("claude-3-opus", "v1:0")
        - "anthropic.claude-3-opus-20240229-v1"       -> ("claude-3-opus", "v1")
        - "claude-3-5-sonnet"                         -> (base, None)
        """
        model_name = foundation_model_id
        version = None
        
        # Remove provider prefix (e.g., "anthropic.")
        if "." in model_name:
            model_name = model_name.split(".", 1)[1]
        
        # Extract version suffix (e.g., "v1:0", "v2:0") - pattern is v<number>:<number> at end
        version_match = re.search(r'(v\d+(?::\d+)?)$', model_name)
        if version_match:
            version = version_match.group(1)
            model_name = model_name[:version_match.start()].rstrip('-')
        elif ":" in model_name:
            # Fallback: check if the part after the last colon looks like a version
            parts = model_name.split(":")
            potential_version = parts[-1]
            if potential_version and potential_version != '0' and (potential_version.isdigit() or re.match(r'^v\d+:\d+$', potential_version)):
                version = potential_version
                model_name = ":".join(parts[:-1]).rstrip('-')
            # Otherwise, treat the colon as part of the model name (not a version separator)
        
        # Remove date suffix if present (e.g., -20240229, -20241022, -20250514)
        model_name = re.sub(r'-\d{8}$', '', model_name)
        
        # Extract base model from known list (after cleaning)
        base_model = None
        for known in ANTHROPIC_MODELS:
            if known in model_name.lower():
                base_model = known
                break

        if not base_model:
            base_model = model_name
            
        return base_model, version

    def resolve_inference_profile(self, region: str, foundation_model_id: str) -> str:
        """Resolve foundation model ID to invokeable inference profile ID."""
        prefix = self.get_region_prefix(region)

        base_model, version = self._extract_base_model(foundation_model_id)

        profile = f"{prefix.value}.anthropic.{base_model}"
        if version:
            # Version already includes prefix like 'v1:0' or ':0', add separator
            profile += version if version.startswith(':') else f":{version}"
        elif foundation_model_id.endswith(':0') and not base_model.endswith(':0'):
            # Preserve legacy :0 format that _extract_base_model intentionally
            # does not treat as a version suffix (only if base_model doesn't
            # already contain the :0)
            profile += ":0"
            
        return profile

    def resolve_model(self, region: str, foundation_model_id: str) -> ModelResolveResponse:
        """Resolve foundation model to invokeable identifier for region."""
        region_lower = region.lower()
        prefix = self.get_region_prefix(region_lower)
        base_model, version = self._extract_base_model(foundation_model_id)
        requires_inference_profile_region = region_lower in self.INFERENCE_PROFILE_ONLY_REGIONS

        # Resolve to inference profile if version suffix is present OR region requires it
        if version or requires_inference_profile_region:
            resolved = self.resolve_inference_profile(region_lower, foundation_model_id)
            is_inference_profile = True
        else:
            resolved = foundation_model_id
            is_inference_profile = False

        return ModelResolveResponse(
            region=region_lower,
            requested_model=foundation_model_id,
            resolved_model=resolved,
            is_inference_profile=is_inference_profile,
            prefix_used=prefix.value,
        )

    def get_region_map(self) -> dict:
        """Get full region to prefix mapping."""
        return {region: prefix.value for region, prefix in REGION_PREFIX_MAP.items()}

    def get_supported_models(self) -> list[str]:
        """Get list of known Anthropic model base names."""
        return ANTHROPIC_MODELS.copy()
