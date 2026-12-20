import { apiGet, apiPost } from "./http";
import type {
  FactCatalog,
  RulePreviewRequest,
  RulePreviewResult,
  RuleSummaryRead,
  RuleVersionFormCreate,
  RuleVersionSummary,
} from "./types";

export const getRules = () => apiGet<RuleSummaryRead[]>("/rules");

export const getRuleVersions = (ruleKey: string) =>
  apiGet<RuleVersionSummary[]>(`/rules/${encodeURIComponent(ruleKey)}/versions`);

export const getFactCatalog = () => apiGet<FactCatalog>("/rules/fact-catalog");

export const createRuleVersion = (payload: RuleVersionFormCreate) =>
  apiPost<RuleVersionSummary>("/rules/versions", payload);

export const previewRule = (payload: RulePreviewRequest) =>
  apiPost<RulePreviewResult>("/rules/preview", payload);
