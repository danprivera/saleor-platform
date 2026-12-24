// Fires when saleor-beat has sent no scheduled job for 10 minutes. "Running"
// proves nothing: beat can stop sending while its container stays healthy.
//
// Can be deployed on its own (see DEPLOYMENT.md). Deploy it after beat is
// sending, or it fires straight away.
@description('Azure region; must be the region of the workspace.')
param location string

@description('Resource ID of the Log Analytics workspace that receives the Container Apps console logs.')
param workspaceId string

@description('Resource IDs of the action groups to notify. Empty: the alert is only visible in Azure Monitor.')
param actionGroupIds array = []

resource beatSilent 'Microsoft.Insights/scheduledQueryRules@2023-12-01' = {
  name: 'saleor-beat-silent'
  location: location
  properties: {
    displayName: 'saleor-beat has sent no job for 10 minutes'
    description: 'Celery beat sends jobs every 30 seconds. None in 10 minutes means scheduled work (search indexing, price recalculation, expiry) has stopped, even if the container reports Running.'
    severity: 1
    enabled: true
    scopes: [
      workspaceId
    ]
    // Billed per rule by frequency; every 10 minutes is the cheapest that still
    // checks each window once.
    evaluationFrequency: 'PT10M'
    windowSize: 'PT10M'
    criteria: {
      allOf: [
        {
          // summarize without "by" returns one row with 0 when nothing matches,
          // so silence is a value the rule can compare, not missing data.
          query: 'ContainerAppConsoleLogs_CL | where ContainerAppName_s == "saleor-beat" and Log_s has "Sending due task" | summarize Sends = count()'
          metricMeasureColumn: 'Sends'
          timeAggregation: 'Total'
          operator: 'LessThan'
          threshold: 1
          failingPeriods: {
            numberOfEvaluationPeriods: 1
            minFailingPeriodsToAlert: 1
          }
        }
      ]
    }
    autoMitigate: true
    actions: {
      actionGroups: actionGroupIds
    }
  }
}
