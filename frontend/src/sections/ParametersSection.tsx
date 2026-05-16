import { useState } from "react";
import { Panel } from "../components/Panel";
import type { VehicleParameter } from "../types/contracts";

interface Props {
  parameters: VehicleParameter[];
  onUpdateParameter: (name: string, value: number) => Promise<void>;
}

export function ParametersSection({ parameters, onUpdateParameter }: Props) {
  const [draftValues, setDraftValues] = useState<Record<string, string>>({});

  return (
    <Panel title="Parameter Console" eyebrow="Website-native parameter editing for core flight tuning">
      <div className="parameter-list">
        {parameters.map((parameter) => (
          <div className="parameter-row" key={parameter.name}>
            <div>
              <strong>{parameter.name}</strong>
              <span>{parameter.description}</span>
            </div>
            <div>
              <strong>{parameter.category}</strong>
              <span>{parameter.unit}</span>
            </div>
            <div className="parameter-edit">
              <input
                type="number"
                value={draftValues[parameter.name] ?? String(parameter.value)}
                onChange={(event) =>
                  setDraftValues((current) => ({
                    ...current,
                    [parameter.name]: event.target.value,
                  }))
                }
              />
              <button onClick={() => void onUpdateParameter(parameter.name, Number(draftValues[parameter.name] ?? parameter.value))}>
                Set
              </button>
            </div>
          </div>
        ))}
      </div>
    </Panel>
  );
}
