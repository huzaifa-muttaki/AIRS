import type { Project, UploadProjectInput } from "@/types/project"

/**
 * In-memory mock store. A real backend replaces this whole file; nothing
 * outside `services/project.service.ts` imports from here.
 */
const projects: Project[] = [
  {
    id: "proj-inventory-api",
    name: "Inventory API",
    description: "FastAPI microservice for warehouse stock synchronization",
    repository: "github.com/airslabs/inventory-api",
    language: "Python",
    framework: "FastAPI",
    techStack: ["Python", "FastAPI", "PostgreSQL", "Docker"],
    linesOfCode: 12480,
    createdAt: "2026-05-02T09:00:00Z",
    latestJobId: "job-inventory-api-1",
    latestJobStage: "report_generated",
    latestReportId: "report-inventory-api-1",
    deploymentConfidence: 84,
    latestValidationStatus: "Ready for Staging",
    cloudCostRisk: "Medium",
    lastValidatedAt: "2026-07-24T14:32:00Z",
  },
  {
    id: "proj-student-erp",
    name: "Student ERP",
    description: "Full-stack academic records and enrollment platform",
    repository: "github.com/airslabs/student-erp",
    language: "Python",
    framework: "Django",
    techStack: ["Python", "Django", "MySQL", "Redis"],
    linesOfCode: 34210,
    createdAt: "2026-04-11T09:00:00Z",
    latestJobId: "job-student-erp-1",
    latestJobStage: "report_generated",
    latestReportId: "report-student-erp-1",
    deploymentConfidence: 78,
    latestValidationStatus: "Needs Improvement",
    cloudCostRisk: "Low",
    lastValidatedAt: "2026-07-23T09:10:00Z",
  },
  {
    id: "proj-ecommerce",
    name: "E-Commerce Platform",
    description: "Headless storefront with checkout and payments service",
    repository: "github.com/airslabs/ecommerce-platform",
    language: "Python",
    framework: "FastAPI",
    techStack: ["Python", "FastAPI", "Docker", "Kubernetes"],
    linesOfCode: 58620,
    createdAt: "2026-03-20T09:00:00Z",
    latestJobId: "job-ecommerce-1",
    latestJobStage: "report_generated",
    latestReportId: "report-ecommerce-1",
    deploymentConfidence: 91,
    latestValidationStatus: "Production Ready",
    cloudCostRisk: "Medium",
    lastValidatedAt: "2026-07-22T18:45:00Z",
  },
  {
    id: "proj-payments-gateway",
    name: "Payments Gateway",
    description: "PCI-adjacent transaction routing and reconciliation service",
    repository: "github.com/airslabs/payments-gateway",
    language: "Python",
    framework: "FastAPI",
    techStack: ["Python", "FastAPI", "PostgreSQL", "Docker"],
    linesOfCode: 21870,
    createdAt: "2026-06-01T09:00:00Z",
    latestJobId: null,
    latestJobStage: null,
    latestReportId: null,
    deploymentConfidence: null,
    latestValidationStatus: null,
    cloudCostRisk: "High",
    lastValidatedAt: null,
  },
  {
    id: "proj-notification-service",
    name: "Notification Service",
    description: "Event-driven email, SMS, and push dispatch pipeline",
    repository: "github.com/airslabs/notification-service",
    language: "Python",
    framework: "FastAPI",
    techStack: ["Python", "FastAPI", "Redis", "Docker"],
    linesOfCode: 9340,
    createdAt: "2026-06-15T09:00:00Z",
    latestJobId: null,
    latestJobStage: null,
    latestReportId: null,
    deploymentConfidence: null,
    latestValidationStatus: null,
    cloudCostRisk: "Low",
    lastValidatedAt: null,
  },
]

export const projectsStore = {
  list(): Project[] {
    return projects
  },

  getById(id: string): Project | undefined {
    return projects.find((p) => p.id === id)
  },

  create(input: UploadProjectInput): Project {
    const id = `proj-${input.name.toLowerCase().replace(/[^a-z0-9]+/g, "-")}-${Date.now()}`
    const project: Project = {
      id,
      name: input.name,
      description: "Newly uploaded project — awaiting first validation run",
      repository: input.source === "github" ? input.sourceRef : "—",
      language: "Python",
      framework: "FastAPI",
      techStack: ["Python", "FastAPI", "Docker", "PostgreSQL"],
      linesOfCode: 12480,
      createdAt: new Date().toISOString(),
      latestJobId: null,
      latestJobStage: null,
      latestReportId: null,
      deploymentConfidence: null,
      latestValidationStatus: null,
      cloudCostRisk: null,
      lastValidatedAt: null,
    }
    projects.unshift(project)
    return project
  },

  update(id: string, patch: Partial<Project>): Project | undefined {
    const project = projects.find((p) => p.id === id)
    if (!project) return undefined
    Object.assign(project, patch)
    return project
  },
}
