const domain = "smart_thermal_planner";

/**
 * Server-side client. Supply the Home Assistant URL and credential through your
 * server configuration. Reuse the dashboard's authorization for each route.
 */
export function createPlannerClient({ homeAssistantUrl, accessToken, fetchImpl = fetch }) {
  const request = async (path, method, data) => {
    const response = await fetchImpl(new URL(path, homeAssistantUrl), {
      method,
      headers: {
        Authorization: `Bearer ${accessToken}`,
        "Content-Type": "application/json",
      },
      body: data === undefined ? undefined : JSON.stringify(data),
    });
    if (!response.ok) {
      throw new Error(`Home Assistant request failed (${response.status})`);
    }
    return response.json();
  };
  return {
    async status() {
      const result = await request(`/api/services/${domain}/get_status?return_response`, "POST", {});
      return result.service_response;
    },
    schedule({ arrival, temperature, absenceTemperature }) {
      return request(`/api/services/${domain}/schedule_arrival`, "POST", {
        arrival,
        temperature,
        ...(absenceTemperature === undefined ? {} : { absence_temperature: absenceTemperature }),
      });
    },
    cancel() {
      return request(`/api/services/${domain}/cancel_arrival`, "POST", {});
    },
    readEntity(entityId) {
      return request(`/api/states/${encodeURIComponent(entityId)}`, "GET");
    },
  };
}

/** For an existing authenticated Home Assistant WebSocket connection. */
export function statusMessage(id) {
  return { id, type: "call_service", domain, service: "get_status", return_response: true };
}
