import type { JobInfo } from "../types";
import { STATUS_LABELS, formatDate, isActiveStatus } from "../format";

interface JobSidebarProps {
  jobs: JobInfo[];
  selectedJobId: string | null;
  onSelect: (jobId: string) => void;
  onNew: () => void;
}

export function JobSidebar({ jobs, selectedJobId, onSelect, onNew }: JobSidebarProps) {
  return (
    <aside className="sidebar">
      <button type="button" className="button button--primary sidebar__new" onClick={onNew}>
        + Nuevo documento
      </button>
      <div className="sidebar__heading">
        <h2>Trabajos recientes</h2>
        <span>{jobs.length}</span>
      </div>
      {jobs.length === 0 ? (
        <p className="sidebar__empty">
          Todavía no hay conversiones. Tus trabajos se guardan en este equipo para poder
          reanudarlos.
        </p>
      ) : (
        <ul className="job-list">
          {jobs.map((job) => {
            const active = job.id === selectedJobId;
            return (
              <li key={job.id}>
                <button
                  type="button"
                  className={`job-item${active ? " job-item--active" : ""}`}
                  onClick={() => onSelect(job.id)}
                >
                  <span className="job-item__name" title={job.source_name}>
                    {job.source_name}
                  </span>
                  <span className="job-item__meta">
                    <span className={`status-dot status-dot--${job.status}`} aria-hidden="true" />
                    <span>{STATUS_LABELS[job.status]}</span>
                    <span className="job-item__date">{formatDate(job.created_at)}</span>
                  </span>
                  {isActiveStatus(job.status) && job.progress.total > 0 && (
                    <span className="job-item__progress" aria-hidden="true">
                      <span
                        style={{
                          width: `${Math.round(
                            (job.progress.current / job.progress.total) * 100,
                          )}%`,
                        }}
                      />
                    </span>
                  )}
                </button>
              </li>
            );
          })}
        </ul>
      )}
    </aside>
  );
}
