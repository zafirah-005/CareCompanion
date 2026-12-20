import type { CallAnswerRead } from "../api/types";

/** One saved answer as a line of text. A refused or un-heard answer is never
 * shown as a number (the server only sends a severity when capture is "value"). */
export function answerText(answer: CallAnswerRead): string {
  if (answer.capture === "value") return `${answer.symptom}: ${answer.severity ?? "?"}`;
  return `${answer.symptom}: ${answer.capture === "refused" ? "declined to answer" : "not captured"}`;
}
