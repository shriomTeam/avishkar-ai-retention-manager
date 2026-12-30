terraform {
  required_version = ">= 1.9.0"

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 6.0"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.6"
    }
  }

  # State holds secrets, so the EU cell keeps it in an EU bucket (infra/bootstrap/github-cicd.sh makes it).
  backend "gcs" {
    bucket = "avishkar-market-intelligence-tfstate-eu"
    prefix = "retention-manager/prod-eu"
  }
}

provider "google" {
  project = var.project_id
  region  = var.region
}
