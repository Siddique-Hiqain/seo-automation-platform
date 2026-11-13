import { KeywordsActions, KeywordsTab } from "../../components/website/KeywordsTab";
import { PageHeader, useCompany } from "./CompanyLayout";

export function KeywordsPage() {
  const company = useCompany();
  return (
    <div className="space-y-6">
      <PageHeader
        company={company}
        title="Keywords"
        actions={<KeywordsActions websiteId={company.id} />}
      />
      <KeywordsTab websiteId={company.id} />
    </div>
  );
}
