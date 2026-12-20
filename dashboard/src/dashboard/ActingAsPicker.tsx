import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { getUsers } from "../api/dashboard";
import { listFacilities } from "../api/onboarding";
import { setActingUserId } from "../api/http";

/**
 * Dev-only stopgap for the absence of a login system — NOT an authentication
 * mechanism. Picks a facility (reusing the same facilities list the
 * onboarding wizard already fetches), then a user within it, and points
 * every subsequent request's X-Acting-User-Id header at that user via
 * api/http.ts::setActingUserId. A real login page replaces this outright.
 */
export function ActingAsPicker() {
  const { data: facilities, isLoading: facilitiesLoading } = useQuery({
    queryKey: ["facilities"],
    queryFn: listFacilities,
  });
  const [facilityId, setFacilityId] = useState("");
  const [userId, setUserId] = useState("");

  const { data: users, isLoading: usersLoading } = useQuery({
    queryKey: ["users", facilityId],
    queryFn: () => getUsers(facilityId),
    enabled: facilityId !== "",
  });

  if (facilitiesLoading || !facilities) {
    return null;
  }

  return (
    <div className="acting-as-picker">
      <label>
        Facility
        <select
          value={facilityId}
          onChange={(e) => {
            setFacilityId(e.target.value);
            setUserId("");
          }}
        >
          <option value="">Select a facility…</option>
          {facilities.map((facility) => (
            <option key={facility.id} value={facility.id}>
              {facility.name}
            </option>
          ))}
        </select>
      </label>
      <label>
        Acting as
        <select
          value={userId}
          disabled={facilityId === "" || usersLoading || !users}
          onChange={(e) => {
            setUserId(e.target.value);
            setActingUserId(e.target.value);
          }}
        >
          <option value="">Select a user…</option>
          {users?.map((user) => (
            <option key={user.id} value={user.id}>
              {user.full_name} ({user.role})
            </option>
          ))}
        </select>
      </label>
    </div>
  );
}
