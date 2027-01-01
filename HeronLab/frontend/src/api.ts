// The framework's API client. A module keeps its own requests in `modules/<id>/api.ts`.
export { hostBridge, jsonBody, req, RequestError } from "./api/client";
export * from "./api/global";
export * from "./api/agent";
export * from "./api/modules";
export * from "./api/materials";
export * from "./api/mapping";

import { globalApi } from "./api/global";
import { agentApi } from "./api/agent";
import { modulesApi } from "./api/modules";
import { materialsApi } from "./api/materials";

export const api = {
  ...globalApi,
  ...agentApi,
  ...modulesApi,
  ...materialsApi,
};
