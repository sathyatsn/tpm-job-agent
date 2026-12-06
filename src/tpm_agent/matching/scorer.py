from __future__ import annotations

import re

from tpm_agent.config import CandidateProfile
from tpm_agent.models import JobPosting, MatchResult


DEFAULT_NON_PRODUCT_COMPANIES = (
    "tcs",
    "tata consultancy",
    "infosys",
    "wipro",
    "cognizant",
    "accenture",
    "capgemini",
    "hcl",
    "tech mahindra",
    "deloitte",
    "ernst & young",
    "ey ",
    "kpmg",
    "pwc",
    "mphasis",
    "ltimindtree",
    "l&t infotech",
    "mindtree",
    "persistent systems",
    "hexaware",
    "virtusa",
    "genpact",
    "ust global",
    "coforge",
    "zensar",
    "birlasoft",
    "randstad",
    "tek systems",
    "teksystems",
    "adecco",
    "manpower",
    "kelly services",
    "robert half",
)

EXPERIENCE_RANGE_RE = re.compile(
    r"(?:minimum\s+of\s+|at\s+least\s+|min\.?\s*)?"
    r"(\d{1,2})\s*(?:(?:\s*(?:-|–|—|to)\s*(\d{1,2}))|\+)?\s*\+?\s*"
    r"years?(?:\s+of)?\s+"
    r"(?:[a-zA-Z0-9/\-,\s]{0,40}?)?"
    r"(?:experience|exp\b|program\s+management|project\s+management|technical\s+program|tpm|managing)",
    re.IGNORECASE,
)


def extract_required_experience_years(description: str) -> tuple[int, int | None] | None:
    """Extract the primary required years-of-experience window (min_years, max_years_or_None).

    When a JD lists multiple requirements (e.g., '5+ years managing projects' and '3+ years AWS'),
    the highest reasonable minimum (<= 25) represents the overall role seniority requirement.
    """
    if not description:
        return None
    matches: list[tuple[int, int | None]] = []
    for m in EXPERIENCE_RANGE_RE.finditer(description):
        lo = int(m.group(1))
        hi = int(m.group(2)) if m.group(2) else None
        if lo > 25 or (hi is not None and (hi > 25 or hi < lo)):
            continue
        matches.append((lo, hi))
    if not matches:
        return None
    # Pick the primary seniority requirement (highest minimum years)
    matches.sort(key=lambda pair: (pair[0], pair[1] or pair[0]), reverse=True)
    return matches[0]


class JobScorer:
    """Scores discovered job postings specifically for Technical Program Manager (TPM) fit."""

    def __init__(self, profile: CandidateProfile, min_score: float = 65.0) -> None:
        self.profile = profile
        self.min_score = min_score

    def score(self, job: JobPosting) -> MatchResult:
        score = 0.0
        reasons: list[str] = []
        matched_skills: list[str] = []
        red_flags: list[str] = []

        company_low = f" {job.company.lower().strip()} "
        title_low = job.title.lower()
        desc_low = job.description.lower()
        combined_text = f"{title_low}\n{desc_low}"

        # 0. Product-only & excluded company check
        blocked_companies = [c.lower().strip() for c in self.profile.target_roles.exclude_companies if c.strip()]
        if self.profile.target_roles.product_companies_only:
            blocked_companies.extend(DEFAULT_NON_PRODUCT_COMPANIES)
        for blocked in blocked_companies:
            if re.search(rf"\b{re.escape(blocked.strip())}\b", company_low):
                red_flags.append(f"Excluded non-product/consulting company: '{job.company}'")
                return MatchResult(
                    score=0.0,
                    passed=False,
                    reasons=[],
                    matched_skills=[],
                    red_flags=red_flags,
                )

        # 1. Hard exclusion check (e.g., Intern, Junior, Sales, Marketing, Principal, Director)
        for excluded in self.profile.target_roles.exclude_titles:
            ex_low = excluded.lower().strip()
            if ex_low and re.search(rf"\b{re.escape(ex_low)}\b", title_low):
                red_flags.append(f"Excluded title keyword: '{excluded}'")
                return MatchResult(
                    score=0.0,
                    passed=False,
                    reasons=[],
                    matched_skills=[],
                    red_flags=red_flags,
                )

        # 1b. Required years-of-experience hard gate (e.g., 4-7 years)
        min_exp = self.profile.target_roles.min_experience_years
        max_exp = self.profile.target_roles.max_experience_years
        if min_exp is not None or max_exp is not None:
            parsed_exp = extract_required_experience_years(job.description)
            if parsed_exp is not None:
                req_min, req_max = parsed_exp
                if max_exp is not None and req_min > max_exp:
                    red_flags.append(
                        f"Requires {req_min}+ yrs experience (above target window {min_exp or 0}-{max_exp} yrs)"
                    )
                    return MatchResult(
                        score=0.0,
                        passed=False,
                        reasons=[],
                        matched_skills=[],
                        red_flags=red_flags,
                    )
                if min_exp is not None:
                    if req_max is not None and req_max < min_exp:
                        red_flags.append(
                            f"Requires {req_min}-{req_max} yrs experience (below target window {min_exp}-{max_exp or '+'} yrs)"
                        )
                        return MatchResult(
                            score=0.0,
                            passed=False,
                            reasons=[],
                            matched_skills=[],
                            red_flags=red_flags,
                        )
                    if req_max is None and req_min < min_exp:
                        red_flags.append(
                            f"Requires {req_min}+ yrs experience (below target window {min_exp}-{max_exp or '+'} yrs)"
                        )
                        return MatchResult(
                            score=0.0,
                            passed=False,
                            reasons=[],
                            matched_skills=[],
                            red_flags=red_flags,
                        )
                range_str = f"{req_min}-{req_max}" if req_max is not None else f"{req_min}+"
                reasons.append(f"Experience requirement ({range_str} yrs) fits target window")

        # 2. Title relevance (up to 45 points)
        title_points = 0.0
        for inc in self.profile.target_roles.include_titles:
            inc_low = inc.lower().strip()
            if inc_low and inc_low in title_low:
                title_points = max(title_points, 45.0)
                reasons.append(f"Strong title match: '{inc}'")
                break
        if title_points == 0.0:
            if re.search(r"\btpm\b", title_low):
                title_points = 40.0
                reasons.append("Title matches TPM acronym")
            elif "program manager" in title_low and any(
                kw in combined_text
                for kw in ("technical", "engineering", "infrastructure", "platform", "cloud", "ai")
            ):
                title_points = 32.0
                reasons.append("Program Manager role with technical scope")
            else:
                red_flags.append("Title does not clearly indicate a Technical Program Manager role")
        score += title_points

        # 3. Core skills & domain overlap (up to 35 points)
        core_skills = self.profile.skills_and_domains.core_skills
        for skill in core_skills:
            if skill.lower() in combined_text:
                matched_skills.append(skill)

        if core_skills:
            if desc_low:
                # 5+ matched skills earns full skill points
                skill_ratio = min(len(matched_skills) / min(5, len(core_skills)), 1.0)
                skill_points = round(skill_ratio * 25.0, 1)
                score += skill_points
                if matched_skills:
                    reasons.append(
                        f"Matched {len(matched_skills)} core skills ({', '.join(matched_skills[:5])})"
                    )
            else:
                # Some portals/company pages only expose title + URL on the listing page
                score += 15.0
                reasons.append("Listing summary only; neutral skill baseline applied")

        domain_hits = [
            d
            for d in self.profile.skills_and_domains.domain_preferences
            if any(tok in combined_text for tok in d.lower().split() if len(tok) > 2)
        ]
        if domain_hits:
            score += min(len(domain_hits) * 5.0, 10.0)
            reasons.append(f"Domain fit: {', '.join(domain_hits[:3])}")

        # 4. Location & remote preference (up to 15 points, or hard gate if strict_locations=True)
        loc_low = job.location.lower()
        preferred_locs = [p.lower() for p in self.profile.target_roles.preferred_locations if p.strip()]
        loc_matched = any(p in loc_low for p in preferred_locs)
        if not loc_matched and job.remote and "remote" in preferred_locs:
            loc_matched = True

        if self.profile.target_roles.strict_locations and preferred_locs and not loc_matched:
            red_flags.append(
                f"Location '{job.location}' does not match strict locations ({', '.join(self.profile.target_roles.preferred_locations)})"
            )
            return MatchResult(
                score=0.0,
                passed=False,
                reasons=reasons,
                matched_skills=matched_skills,
                red_flags=red_flags,
            )

        if self.profile.target_roles.remote_only and not job.remote and "remote" not in loc_low:
            red_flags.append(f"Remote-only required, but job location is '{job.location}'")
            score = max(0.0, score - 25.0)
        else:
            if loc_matched:
                score += 15.0
                reasons.append(f"Location '{job.location}' matches preferences")
            elif loc_low in ("unknown", "see posting", ""):
                score += 8.0
                reasons.append("Location unspecified on listing")

        # 5. Salary check (up to 5 points or penalty if below floor)
        min_sal = self.profile.target_roles.min_salary_usd
        if min_sal and job.salary_max and job.salary_max < min_sal:
            red_flags.append(
                f"Listed max salary (${job.salary_max:,}) below minimum (${min_sal:,})"
            )
            score = max(0.0, score - 20.0)
        elif min_sal and job.salary_max and job.salary_max >= min_sal:
            score += 5.0
            reasons.append(f"Compensation meets target (${job.salary_max:,}+)")
        else:
            score += 5.0  # No salary penalty when undisclosed

        final_score = round(min(max(score, 0.0), 100.0), 1)
        passed = final_score >= self.min_score and not any(
            rf.startswith("Excluded")
            or rf.startswith("Remote-only")
            or rf.startswith("Location '")
            or rf.startswith("Requires ")
            for rf in red_flags
        )
        return MatchResult(
            score=final_score,
            passed=passed,
            reasons=reasons,
            matched_skills=matched_skills,
            red_flags=red_flags,
        )
